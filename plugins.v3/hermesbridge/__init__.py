# -*- coding: utf-8 -*-
"""
虾虾桥接（HermesBridge）
把 MoviePilot 的通知推送给 Hermes（虾虾），由虾虾判断后再决定是否推微信。

实现方式：轮询 MP 自身的 message 表（所有插件发通知都会落库），
按用户勾选的消息类型过滤后 POST 给 Hermes 的 OpenAI 兼容接口。
零侵入：不 hook 任何 MP 内部函数，不影响 MP 原有通知。
"""
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import requests
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select

from app.core.event import eventmanager
from app.db.models.message import Message as MPNotify
from app.db.session import ScopedSession
from app.log import logger
from app.plugins import _PluginBase
from app.schemas.types import EventType


# MP 通知类型（message.mtype 的实际取值）
ALL_TYPES = ["订阅", "资源下载", "整理入库", "插件", "站点", "手动处理", "未分类", "其它"]

# 密钥文件：容器内 /config/hermesbridge.key（600）。
# 配置框留空时自动从这里读取，因此无需在界面上填写 API Key。
KEY_FILE = "/config/hermesbridge.key"
# 微信推送 webhook 的鉴权 token（600），由宿主机 hermes-webpush 服务校验
WEBHOOK_TOKEN_FILE = "/config/webpush_token"

# 新建插件时默认勾选的类型（站点签到/监控类太吵，默认关掉）
DEFAULT_TYPES = ["订阅", "资源下载", "整理入库", "插件"]


class HermesBridge(_PluginBase):
    """把 MP 通知转发给 Hermes（虾虾）。"""

    plugin_name = "虾虾桥接"
    plugin_desc = "把 MoviePilot 的通知推送给虾虾，可按类型筛选，由虾虾判断后决定是否推微信"
    plugin_icon = "Hermes.png"
    plugin_color = "#7C4DFF"
    plugin_version = "1.1.1"
    plugin_author = "虾虾"
    author_url = "https://github.com/meeryang/MoviePilot-Plugins"
    plugin_config_prefix = "hermesbridge_"
    plugin_order = 27
    auth_level = 1

    _enabled: bool = False
    _hermes_url: str = "http://192.168.31.18:8766"
    _api_key: str = ""
    _webhook_token: str = ""
    _push_types: List[str] = []
    _interval: int = 60
    _dedupe_minutes: int = 120
    _max_batch: int = 5
    _prefix: str = "[MP]"

    # 运行时
    _last_id: int = 0
    _recent: Dict[str, float] = {}
    _thread: Optional[threading.Thread] = None
    _stop: bool = False
    _pushed: int = 0
    _skipped: int = 0
    _failed: int = 0
    _last_error: str = ""

    def init_plugin(self, config: Optional[Dict[str, Any]] = None) -> None:
        self._stop = True
        time.sleep(0.2)
        self._enabled = False
        self._push_types = list(DEFAULT_TYPES)
        self._api_key = self._read_key_file()
        self._webhook_token = self._read_webhook_token()
        data = self.get_data("state") or {}

        if config:
            self._enabled = bool(config.get("enabled"))
            self._hermes_url = (config.get("hermes_url") or "http://192.168.31.18:8766").strip().rstrip("/")
            self._api_key = (config.get("api_key") or "").strip()
            if not self._api_key:
                self._api_key = self._read_key_file()
            self._webhook_token = (config.get("webhook_token") or "").strip() or self._read_webhook_token()
            pt = config.get("push_types")
            if isinstance(pt, str):
                pt = [x.strip() for x in pt.replace("，", ",").split(",") if x.strip()]
            self._push_types = [str(x) for x in (pt or DEFAULT_TYPES)]
            try:
                self._interval = max(int(config.get("interval") or 60), 20)
            except Exception:
                self._interval = 60
            try:
                self._dedupe_minutes = max(int(config.get("dedupe_minutes") or 120), 0)
            except Exception:
                self._dedupe_minutes = 120
            try:
                self._max_batch = min(max(int(config.get("max_batch") or 5), 1), 20)
            except Exception:
                self._max_batch = 5
            self._prefix = (config.get("prefix") or "[MP]").strip()

        self._last_id = int(data.get("last_id") or 0)
        self._pushed = int(data.get("pushed") or 0)
        self._skipped = int(data.get("skipped") or 0)
        self._failed = int(data.get("failed") or 0)
        self._last_error = str(data.get("last_error") or "")

        if not self._enabled:
            logger.info("【虾虾桥接】未启用")
            return
        if not self._webhook_token:
            logger.warn("【虾虾桥接】未配置 Webhook Token，无法推送微信")
            return

        # 首次启动：只记录当前最大 id，避免把历史通知全推一遍
        if not self._last_id:
            self._last_id = self._max_id()
            self._save_state()
            logger.info(f"【虾虾桥接】初始化基线 id={self._last_id}")

        self._stop = False
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        logger.info(f"【虾虾桥接】已启动，每 {self._interval}s 检查一次，类型={','.join(self._push_types)}")

    # ---------- 内部 ----------

    def _save_state(self) -> None:
        self.save_data("state", {
            "last_id": self._last_id,
            "pushed": self._pushed,
            "skipped": self._skipped,
            "failed": self._failed,
            "last_error": self._last_error[:300],
        })

    @staticmethod
    def _read_key_file() -> str:
        """从密钥文件读取 API Key（配置框留空时的兜底）。"""
        try:
            with open(KEY_FILE, "r", encoding="utf-8") as fp:
                return fp.read().strip()
        except Exception as err:  # noqa: BLE001
            logger.warn(f"【虾虾桥接】读取密钥文件 {KEY_FILE} 失败：{err}")
            return ""

    @staticmethod
    def _read_webhook_token() -> str:
        """读取微信推送 webhook 的鉴权 token。"""
        try:
            with open(WEBHOOK_TOKEN_FILE, "r", encoding="utf-8") as fp:
                return fp.read().strip()
        except Exception as err:  # noqa: BLE001
            logger.warn(f"【虾虾桥接】读取 webhook token 失败：{err}")
            return ""

    def _max_id(self) -> int:
        """当前 message 表最大 id。"""
        try:
            session = ScopedSession()
            try:
                row = session.execute(
                    select(MPNotify.id).order_by(MPNotify.id.desc()).limit(1)
                ).scalar()
                return int(row or 0)
            finally:
                session.close()
        except Exception as err:  # noqa: BLE001
            logger.error(f"【虾虾桥接】读取 message 表失败：{err}")
            return 0

    def _fetch_new(self) -> List[Dict[str, Any]]:
        """取 id > last_id 的新通知（按 id 升序）。"""
        out: List[Dict[str, Any]] = []
        session = ScopedSession()
        try:
            rows = session.execute(
                select(MPNotify)
                .where(MPNotify.id > self._last_id)
                .order_by(MPNotify.id.asc())
                .limit(self._max_batch)
            ).scalars().all()
            for r in rows:
                out.append({
                    "id": int(r.id or 0),
                    "mtype": (r.mtype or "").strip(),
                    "title": (r.title or "").strip(),
                    "text": (r.text or "").strip(),
                    "source": (r.source or "").strip(),
                    "reg_time": (r.reg_time or "").strip(),
                    "link": (r.link or "").strip(),
                })
        finally:
            session.close()
        return out

    def _dedupe_key(self, item: Dict[str, Any]) -> str:
        return f"{item['mtype']}|{item['title']}"

    def _is_dup(self, item: Dict[str, Any]) -> bool:
        if self._dedupe_minutes <= 0:
            return False
        key = self._dedupe_key(item)
        now = time.time()
        last = self._recent.get(key, 0)
        if now - last < self._dedupe_minutes * 60:
            return True
        self._recent[key] = now
        # 清理过期
        if len(self._recent) > 200:
            cut = now - self._dedupe_minutes * 60
            self._recent = {k: v for k, v in self._recent.items() if v >= cut}
        return False

    def _post(self, item: Dict[str, Any]) -> bool:
        """把一条通知推给 Hermes。"""
        body = (item["text"] or "").strip()
        if len(body) > 1500:
            body = body[:1500] + "\n…（已截断）"
        content = (
            f"{self._prefix}【{item['mtype'] or '通知'}】{item['title']}\n"
            f"时间：{item['reg_time']}\n"
            f"来源：{item['source'] or '未知'}\n"
            f"内容：{body}\n"
            f"链接：{item['link'] or '无'}"
        )
        try:
            resp = requests.post(
                f"{self._hermes_url}/push",
                headers={
                    "Content-Type": "application/json",
                    "X-Token": self._webhook_token,
                },
                json={"title": "", "text": content},
                timeout=45,
            )
            # 200 = 已发送；202 = 微信 session 未就绪，已入队待补推（也算接收成功）
            if resp.status_code in (200, 202):
                if resp.status_code == 202:
                    logger.info("【虾虾桥接】微信 session 未就绪，已入队等待补推")
                return True
            self._last_error = f"HTTP {resp.status_code}: {resp.text[:160]}"
            return False
        except Exception as err:  # noqa: BLE001
            self._last_error = f"{type(err).__name__}: {str(err)[:160]}"
            return False

    def _tick(self) -> None:
        items = self._fetch_new()
        if not items:
            return
        for item in items:
            self._last_id = max(self._last_id, item["id"])
            mt = item["mtype"] or "未分类"
            if mt not in self._push_types:
                self._skipped += 1
                continue
            if self._is_dup(item):
                self._skipped += 1
                continue
            if self._post(item):
                self._pushed += 1
                logger.info(f"【虾虾桥接】已推送 #{item['id']} [{mt}] {item['title'][:30]}")
            else:
                self._failed += 1
                logger.warn(f"【虾虾桥接】推送失败 #{item['id']}：{self._last_error}")
        self._save_state()

    def _loop(self) -> None:
        while not self._stop:
            try:
                self._tick()
            except Exception as err:  # noqa: BLE001
                logger.error(f"【虾虾桥接】轮询异常：{err}")
            for _ in range(self._interval):
                if self._stop:
                    break
                time.sleep(1)

    # ---------- MP 接口 ----------

    def get_state(self) -> bool:
        return self._enabled

    @staticmethod
    def get_command() -> List[Dict[str, Any]]:
        return []

    def get_api(self) -> List[Dict[str, Any]]:
        return []

    def get_form(self) -> Tuple[List[dict], Dict[str, Any]]:
        type_opts = [{"title": t, "value": t} for t in ALL_TYPES]
        return [
            {
                "component": "VForm",
                "content": [
                    {
                        "component": "VRow",
                        "content": [
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 3},
                                "content": [{
                                    "component": "VSwitch",
                                    "props": {"model": "enabled", "label": "启用插件"},
                                }],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 5},
                                "content": [{
                                    "component": "VTextField",
                                    "props": {"model": "hermes_url", "label": "Hermes 地址",
                                              "placeholder": "http://192.168.31.18:8642"},
                                }],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 4},
                                "content": [{
                                    "component": "VTextField",
                                    "props": {"model": "webhook_token", "label": "Webhook Token（可留空）",
                                              "type": "password",
                                              "hint": "留空则自动读取容器内 /config/webpush_token",
                                              "persistent-hint": True},
                                }],
                            },
                        ],
                    },
                    {
                        "component": "VRow",
                        "content": [
                            {
                                "component": "VCol",
                                "props": {"cols": 12},
                                "content": [{
                                    "component": "VSelect",
                                    "props": {
                                        "model": "push_types", "label": "推送消息类型（多选）",
                                        "items": type_opts, "multiple": True, "chips": True,
                                        "hint": "只推送勾选的类型。「站点」多为签到/监控刷屏、「未分类」是第三方插件通知，默认不勾",
                                        "persistent-hint": True,
                                    },
                                }],
                            },
                        ],
                    },
                    {
                        "component": "VRow",
                        "content": [
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 3},
                                "content": [{
                                    "component": "VTextField",
                                    "props": {"model": "interval", "label": "检查间隔(秒)",
                                              "type": "number", "placeholder": "60"},
                                }],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 3},
                                "content": [{
                                    "component": "VTextField",
                                    "props": {"model": "dedupe_minutes", "label": "同标题去重(分钟)",
                                              "type": "number", "placeholder": "120"},
                                }],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 3},
                                "content": [{
                                    "component": "VTextField",
                                    "props": {"model": "max_batch", "label": "单次最多推送",
                                              "type": "number", "placeholder": "5"},
                                }],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 3},
                                "content": [{
                                    "component": "VTextField",
                                    "props": {"model": "prefix", "label": "消息前缀",
                                              "placeholder": "[MP]"},
                                }],
                            },
                        ],
                    },
                    {
                        "component": "VAlert",
                        "props": {
                            "type": "info", "variant": "tonal", "density": "compact",
                            "text": "原理：轮询 MoviePilot 的 message 表（所有插件通知都会落库），"
                                    "按类型筛选后把内容 POST 给虾虾。零侵入，不影响 MP 原有通知。",
                        },
                    },
                ],
            }
        ], {
            "enabled": False,
            "hermes_url": "http://192.168.31.18:8766",
            "api_key": "",
            "webhook_token": "",
            "push_types": list(DEFAULT_TYPES),
            "interval": 60,
            "dedupe_minutes": 120,
            "max_batch": 5,
            "prefix": "[MP]",
        }

    def get_page(self) -> List[dict]:
        cards = [
            {"component": "VCol", "props": {"cols": 12, "md": 3},
             "content": [{"component": "VCard", "props": {"variant": "tonal", "color": "primary"},
                          "content": [{"component": "VCardText", "props": {"class": "text-center"},
                                       "content": [
                                           {"component": "div", "props": {"class": "text-caption"}, "text": "已推送"},
                                           {"component": "div", "props": {"class": "text-h6"}, "text": str(self._pushed)},
                                       ]}]}]},
            {"component": "VCol", "props": {"cols": 12, "md": 3},
             "content": [{"component": "VCard", "props": {"variant": "tonal", "color": "secondary"},
                          "content": [{"component": "VCardText", "props": {"class": "text-center"},
                                       "content": [
                                           {"component": "div", "props": {"class": "text-caption"}, "text": "已跳过"},
                                           {"component": "div", "props": {"class": "text-h6"}, "text": str(self._skipped)},
                                       ]}]}]},
            {"component": "VCol", "props": {"cols": 12, "md": 3},
             "content": [{"component": "VCard", "props": {"variant": "tonal", "color": "error"},
                          "content": [{"component": "VCardText", "props": {"class": "text-center"},
                                       "content": [
                                           {"component": "div", "props": {"class": "text-caption"}, "text": "失败"},
                                           {"component": "div", "props": {"class": "text-h6"}, "text": str(self._failed)},
                                       ]}]}]},
            {"component": "VCol", "props": {"cols": 12, "md": 3},
             "content": [{"component": "VCard", "props": {"variant": "tonal", "color": "info"},
                          "content": [{"component": "VCardText", "props": {"class": "text-center"},
                                       "content": [
                                           {"component": "div", "props": {"class": "text-caption"}, "text": "上次处理 id"},
                                           {"component": "div", "props": {"class": "text-h6"}, "text": str(self._last_id)},
                                       ]}]}]},
        ]
        return [
            {"component": "VRow", "content": cards},
            {"component": "VRow", "content": [
                {"component": "VCol", "props": {"cols": 12}, "content": [
                    {"component": "VAlert", "props": {
                        "type": "error" if self._last_error else "success",
                        "variant": "tonal", "density": "compact",
                        "text": ("最近错误：" + self._last_error) if self._last_error
                                else ("运行中，每 %ss 检查一次，类型：%s" % (self._interval, "、".join(self._push_types))),
                    }}]}]},
        ]

    def stop_service(self) -> None:
        self._stop = True
        self._save_state()
