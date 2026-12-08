"""增强下载管理：MoviePilot 官方 Vue 联邦插件，独立展示与操作全部下载器任务。

设计要点：
1. 不依附 MP 原生下载管理：前端是 sidecar Vue 页面（frontend/dist/assets），
   后端用纯 HTTP 直连 qB / Transmission，不经过 MP 的下载器对象，避免争锁。
2. 接口只保留独立页真正用到的四个：/torrents（读）、/action（暂停/开始/删除）、
   /posters、/fill_posters（封面补全）。全部声明 auth="bear" 走登录会话鉴权。
3. 封面：标题分词 → TMDB 匹配 → posters.json 缓存，后台线程限速补全。

历史：v4 之前是「修改 MP 原生下载页 chunk」的方案，每次 MP 升级 chunk 文件名变化补丁即失效，
v5 起彻底废弃该路线，原生补丁相关代码（桥接拦截、chunk 注入、原生页统计）已全部移除。
"""

import json
import re
import threading
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from apscheduler.triggers.cron import CronTrigger

from app.core.config import settings
from app.sdk.logging import logger
from app.sdk.plugin import _PluginBase
from app.sdk.services import DownloaderHelper

_QB_STATE = {
    "error": "错误", "missingfiles": "文件缺失", "uploading": "做种中", "stalledup": "做种等待",
    "forcedup": "强制做种", "queuedup": "排队做种", "pausedup": "已暂停", "stoppedup": "已停止",
    "checkingup": "校验中", "downloading": "下载中", "stalleddl": "下载等待",
    "forceddl": "强制下载", "queueddl": "排队下载", "pauseddl": "已暂停", "stoppeddl": "已停止",
    "checkingdl": "校验中", "metadl": "获取元数据", "allocating": "分配空间",
    "moving": "移动中", "checkingresume": "校验恢复", "unknown": "未知",
}

# Transmission 状态中文映射
_TR_STATE = {
    "stopped": "已暂停", "check pending": "等待校验", "checking": "校验中",
    "download pending": "等待下载", "downloading": "下载中",
    "seed pending": "等待做种", "seeding": "做种中", "isolated": "错误",
}


def _g(obj: Any, *keys: str, default: Any = None) -> Any:
    """按属性或字典键依次取第一个非 None 值，兼容 qB / TR 两套对象。"""
    for key in keys:
        try:
            val = getattr(obj, key)
        except Exception:
            val = None
        if val is None and isinstance(obj, dict):
            val = obj.get(key)
        if val is not None:
            return val
    return default


def _to_ts(value: Any) -> Optional[int]:
    """把 epoch / datetime 统一成时间戳。"""
    if value is None:
        return None
    try:
        if isinstance(value, datetime):
            return int(value.timestamp())
        return int(float(value))
    except Exception:
        return None


class DownloadMonitor(_PluginBase):
    """qBittorrent / Transmission 下载任务独立管理页（纯 HTTP 直连）。"""

    plugin_name = "下载任务监控"
    plugin_desc = "独立页面查看并操作 qB / Transmission 全部下载任务，支持标签筛选、状态统计与封面补全"
    plugin_icon = ""
    plugin_color = "#1976D2"
    plugin_version = "6.6.2"
    plugin_author = "虾虾"
    author_url = "https://github.com/meeryang/MoviePilot-Plugins"
    plugin_config_prefix = "downloadmonitor_"
    plugin_order = 26
    auth_level = 1

    _enabled: bool = False
    # 仪表板卡片刷新间隔（秒），固定值，不再对外暴露配置
    _interval: int = 15
    _downloaders: List[str] = []
    # 桥接 MP 原生「下载管理」：列出并管理全部下载器的全部任务
    # 最近一次 init_plugin 的实例（reload 后线程/补丁仍取最新配置）
    _inst: Any = None
    # hash → 所属下载器 的短时缓存，用于纠正 MP 传错的 downloader
    _hash_owner: Dict[str, str] = {}
    _hash_owner_ts: float = 0.0
    # 封面：配置开关 / 标题→海报URL缓存 / 待查队列 / 线程状态
    _poster_on: bool = True
    _poster_cache: Dict[str, str] = {}
    _poster_pending: set = set()
    _poster_lock = threading.Lock()
    _poster_dirty: int = 0
    _poster_started: bool = False
    # 原生状态统计缓存
    _raw_merged: Dict[str, int] = {}
    _poster_file: Optional[Path] = None
    # 仪表板短时缓存（类级，避免频繁打下载器）
    _cache: Optional[List[dict]] = None
    _cache_ts: float = 0.0


    def init_plugin(self, config: Optional[Dict[str, Any]] = None) -> None:
        """读取配置；本插件不使用后台线程，全部数据由面板按需拉取。"""
        self._enabled = False
        self._downloaders = []
        self._poster_on = True
        if config:
            self._enabled = bool(config.get("enabled"))
            self._poster_on = bool(config.get("poster_fill", True))
            raw_dl = config.get("downloaders")
            if isinstance(raw_dl, str):
                raw_dl = [x.strip() for x in raw_dl.replace("，", ",").split(",")]
            self._downloaders = [str(n) for n in (raw_dl or []) if n]
        DownloadMonitor._inst = self
        # 种子添加时间采集（前端按日期排序用）：纯 HTTP，后台定时刷新
        try:
            threading.Thread(target=DownloadMonitor._meta_loop, daemon=True).start()
        except Exception as err:  # noqa: BLE001
            logger.debug(f'【下载任务监控】启动日期采集线程失败：{err}')
        if self._enabled:
            try:
                self._poster_start()
            except Exception as err:  # noqa: BLE001
                logger.debug(f"【下载任务监控】启动封面线程失败：{err}")

    # ------------------------------------------------- 下载任务封面（TMDB）
    # 字幕组/压制组、语言、格式等噪声词（命中即丢弃该分组）
    _POSTER_NOISE = (
        "nekomoe", "kissaten", "lolihouse", "kitaujisub", "anti-dei", "baha", "dynamis",
        "orion origin", "mteam", "mteamhd", "jpsc", "webrip", "web-dl", "webdl", "bluray",
        "blu-ray", "remux", "hevc", "avc", "aac", "flac", "dts", "truehd", "atmos", "10bit",
        "8bit", "hdr", "dolby", "vision", "1080p", "2160p", "720p", "480p", "x264", "x265",
        "cht", "chs", "简繁", "中字", "内封", "字幕", "国语", "粤语", "双语", "complete",
        "fhd", "uhd", "hd", "sd", "xvid", "divx",
        "repack", "proper", "internal", "multi",
    )

    @classmethod
    def _poster_tokens(cls, title: Any) -> List[Tuple[str, bool]]:
        """切成候选片段：(文本, 是否括号外)。括号外的通常是片名。"""
        t = unicodedata.normalize("NFKC", str(title or ""))
        t = re.sub(r"\.(mkv|mp4|avi|ts|m2ts|rmvb|iso|wmv|flv)$", " ", t, flags=re.I)
        out: List[Tuple[str, bool]] = []
        for grp in re.findall(r"[\[\{（(【]([^\]\}）)】]*)[\]\}）)】]", t):
            out.append((grp, False))
        outside = re.sub(r"[\[\{（(【][^\]\}）)】]*[\]\}）)】]", " ", t).strip()
        if outside:
            out.insert(0, (outside, True))
        return out

    @classmethod
    def _poster_clean(cls, text: str) -> str:
        """去掉噪声词、年份、集数、音轨/分辨率、发行组尾巴。"""
        t = unicodedata.normalize("NFKC", str(text or ""))
        t = re.sub(
            r"\b(2160p|1080p|1080i|720p|480p|x264|x265|h ?264|h ?265|hevc|avc|remux|bluray|"
            r"blu-?ray|web-?dl|webdl|webrip|hdtv|dts|dts-?hd|aac|ac3|eac3|ddp?|flac|truehd|"
            r"10bit|8bit|hdr|dolby|vision|atmos|proper|repack|internal|complete|multi|chs|cht|"
            r"ma|lpcm|opus|mkv|mp4)\b", " ", t, flags=re.I)
        t = re.sub(r"(?i)\bS\d{1,2}(E\d{1,3})?\b", " ", t)          # S05 / S05E03
        t = re.sub(r"(?i)\bE\d{1,3}\b", " ", t)
        t = re.sub(r"\b\d\.\d\b", " ", t)                     # 5.1 / 7.1
        t = re.split(r"\b(?:19|20)\d{2}\b", t)[0]               # 年份及之后
        t = re.sub(r"(?i)(?:\s*[-–—]\s*|\bep\.?\s*|第\s*)(\d{1,4})(\s*(?:v\d|集|话|話))?\s*$",
                   " ", t)                                        # 结尾集数
        t = re.sub(r"\s*[-–—]\s*[A-Za-z0-9&]+$", " ", t)         # 结尾发行组
        t = re.sub(r"[._\-]+", " ", t)
        t = re.sub(r"\s{2,}", " ", t).strip(" -!·,")
        return t[:80]

    @classmethod
    def _poster_key(cls, title: Any) -> str:
        """主检索键：优先括号外文本，其次最长的有效括号组。"""
        best: Tuple[int, str] = (0, "")
        for text, outside in cls._poster_tokens(title):
            cleaned = cls._poster_clean(text)
            if not cleaned or re.fullmatch(r"[\d\s.]+", cleaned):
                continue
            low = cleaned.lower()
            if any(n in low for n in cls._POSTER_NOISE):
                continue
            score = (1000 if outside else 0) + len(cleaned)
            if score > best[0]:
                best = (score, cleaned)
        return best[1] or cls._poster_clean(str(title or ""))

    @staticmethod
    def _poster_similar(a: str, b: str) -> float:
        """粗略相似度，用于降低 TMDB 错配。"""
        import difflib
        na = re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", str(a or "").lower())
        nb = re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", str(b or "").lower())
        if not na or not nb:
            return 0.0
        if na in nb or nb in na:
            return 1.0
        return difflib.SequenceMatcher(None, na, nb).ratio()

    @classmethod
    def _poster_lookup(cls, title: str) -> str:
        """多候选查 TMDB 海报；结果少时信任 TMDB 排序，多时用相似度筛。"""
        key = str(title or "").strip()
        if not key:
            return ""
        # 纯 hash / 纯数字结尾的任务名没有检索价值
        if re.fullmatch(r"[0-9a-fA-F]{16,}", key) or len(key) < 2:
            return ""
        candidates = [key]
        short = re.sub(r"\s+\d{1,4}$", "", key).strip()
        if short and short != key:
            candidates.append(short)
        words = short.split()
        if len(words) > 4:
            candidates.append(" ".join(words[:4]))
        try:
            from app.modules.themoviedb.tmdbapi import TmdbApi
            api = TmdbApi()
        except Exception as err:  # noqa: BLE001
            logger.debug(f"【下载任务监控】TMDB 不可用：{err}")
            return ""
        for cand in candidates:
            try:
                recs = api.search_multiis(cand) or []
            except Exception as err:  # noqa: BLE001
                logger.debug(f"【下载任务监控】TMDB 检索失败 {cand!r}：{err}")
                continue
            top = [r for r in recs if isinstance(r, dict) and r.get("poster_path")][:4]
            if not top:
                continue
            best_score, best_rec = 0.0, top[0]
            for rec in top:
                names = [rec.get("title"), rec.get("name"),
                         rec.get("original_title"), rec.get("original_name")]
                score = max((cls._poster_similar(cand, n) for n in names if n), default=0.0)
                if score > best_score:
                    best_score, best_rec = score, rec
            # 中日文片名与罗马音/英文标题相似度天然为 0，此时信任 TMDB 的相关度排序
            chosen = best_rec if best_score >= 0.45 else top[0]
            path = chosen.get("poster_path")
            if path:
                return f"https://image.tmdb.org/t/p/w500{path}"
        return ""

    def _poster_load(self) -> None:
        """从插件数据目录读取缓存。"""
        try:
            path = Path(self.get_data_path()) / "posters.json"
            DownloadMonitor._poster_file = path
            if path.exists():
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    DownloadMonitor._poster_cache = {str(k): str(v) for k, v in data.items()}
                    logger.info(f"【{self.plugin_name}】封面缓存载入 {len(data)} 条")
        except Exception as err:  # noqa: BLE001
            logger.debug(f"【下载任务监控】读取封面缓存失败：{err}")

    def _poster_save(self) -> None:
        """把缓存落盘（失败不影响功能）。"""
        path = DownloadMonitor._poster_file
        if not path:
            return
        try:
            with DownloadMonitor._poster_lock:
                data = dict(DownloadMonitor._poster_cache)
                DownloadMonitor._poster_dirty = 0
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        except Exception as err:  # noqa: BLE001
            logger.debug(f"【下载任务监控】写封面缓存失败：{err}")

    def _poster_worker(self) -> None:
        """后台限速补全封面，避免拖慢列表请求。"""
        while True:
            try:
                inst = DownloadMonitor._inst
                if not inst or not getattr(inst, "_enabled", False) \
                        or not getattr(inst, "_poster_on", False):
                    time.sleep(3.0)
                    continue
                with DownloadMonitor._poster_lock:
                    key = DownloadMonitor._poster_pending.pop() if DownloadMonitor._poster_pending else None
                if not key:
                    time.sleep(2.0)
                    continue
                if key in DownloadMonitor._poster_cache:
                    continue
                url = self._poster_lookup(key)
                with DownloadMonitor._poster_lock:
                    DownloadMonitor._poster_cache[key] = url
                    DownloadMonitor._poster_dirty += 1
                if DownloadMonitor._poster_dirty >= 20:
                    self._poster_save()
                time.sleep(0.5)
            except Exception as err:  # noqa: BLE001
                logger.debug(f"【下载任务监控】封面线程异常：{err}")
                time.sleep(2.0)

    def _poster_start(self) -> None:
        """启动封面后台线程（幂等）。"""
        if DownloadMonitor._poster_started or not DownloadMonitor._poster_on:
            return
        if not DownloadMonitor._poster_file:
            self._poster_load()
        DownloadMonitor._poster_started = True
        threading.Thread(target=self._poster_worker, name="dm-poster", daemon=True).start()
        logger.info(f"【{self.plugin_name}】封面补全线程已启动")

    def _apply_posters(self, rows: List[Any]) -> List[Any]:
        """把已知封面写进 task.media.poster，未知标题丢给后台线程。"""
        if not DownloadMonitor._poster_on or not rows:
            return rows
        try:
            from app.schemas.transfer import DownloadTaskMedia
        except Exception:
            return rows
        cache = DownloadMonitor._poster_cache
        queued = 0
        for row in rows:
            media = getattr(row, "media", None)
            if media is not None and getattr(media, "poster", None):
                continue
            key = self._poster_key(getattr(row, "title", None) or getattr(row, "name", None))
            if not key:
                continue
            url = cache.get(key)
            if url is None:
                with DownloadMonitor._poster_lock:
                    if key not in DownloadMonitor._poster_pending:
                        DownloadMonitor._poster_pending.add(key)
                        queued += 1
                continue
            if not url:
                continue
            try:
                if media is not None:
                    media.poster = url
                else:
                    row.media = DownloadTaskMedia(poster=url)
            except Exception:
                try:
                    row.media = DownloadTaskMedia(poster=url)
                except Exception:
                    continue
        if queued:
            logger.debug(f"【下载任务监控】新增 {queued} 个待查封面标题")
        return rows

    def _poster_stats(self) -> Dict[str, int]:
        cache = DownloadMonitor._poster_cache
        return {"cached": len(cache), "hit": sum(1 for v in cache.values() if v),
                "miss": sum(1 for v in cache.values() if not v),
                "pending": len(DownloadMonitor._poster_pending)}

    # ------------------------------------------------- 原生「下载管理」桥接


    def get_state(self) -> bool:
        return self._enabled

    def stop_service(self) -> None:
        """插件停用/卸载时还原原生方法。"""
        return None

    # ------------------------------------------------------------------ 配置表单
    def get_form(self) -> Tuple[Optional[List[dict]], Dict[str, Any]]:
        """精简配置：只保留开关、桥接开关、下载器过滤。

        注意：这里绝不能实例化 DownloaderHelper 等运行时服务，启动期校验表单时会争锁死。
        """

        def col(md: int, *content) -> dict:
            return {"component": "VCol", "props": {"cols": 12, "md": md}, "content": list(content)}

        def switch(model: str, label: str, hint: str = "") -> dict:
            props: Dict[str, Any] = {"model": model, "label": label,
                                     "color": "primary", "hide-details": "auto"}
            if hint:
                props["hint"], props["persistent-hint"] = hint, True
            return {"component": "VSwitch", "props": props}

        def field(model: str, label: str, placeholder: str = "", hint: str = "") -> dict:
            props: Dict[str, Any] = {"model": model, "label": label,
                                     "variant": "outlined", "density": "comfortable"}
            if placeholder:
                props["placeholder"] = placeholder
            if hint:
                props["hint"], props["persistent-hint"] = hint, True
            return {"component": "VTextField", "props": props}

        rows = [
            {"component": "VRow", "content": [
                col(4, switch("enabled", "启用插件")),
                col(4, field("downloaders", "统计的下载器(逗号分隔)", "留空=全部")),
                col(4, switch("poster_fill", "自动补封面（TMDB）")),
            ]},
            {"component": "VRow", "content": [
                col(12, {"component": "VAlert",
                         "props": {"type": "info", "variant": "tonal",
                                   "text": "桥接开启后，MoviePilot 自带「下载管理」会列出全部下载器"
                                           "（qB + TR）的全部任务，并支持暂停 / 开始 / 删除 / "
                                           "改标签 / 限速；关闭则恢复 MP 原生行为。"}}),
            ]},
        ]
        defaults = {"enabled": False, "downloaders": "", "poster_fill": True}
        return [{"component": "VForm", "content": rows}], defaults

    # ------------------------------------------------------------------ 插件页
    # ------------------------------------------------- 原生状态统计（7 分类）
    # 顺序即页面展示顺序：(键, 中文, 图标)
    _STAT_ITEMS = (
        ("downloading", "下载中", "mdi-download"),
        ("uploading", "上传中", "mdi-arrow-up-bold"),
        ("seeding", "做种中", "mdi-upload"),
        ("completed", "完成", "mdi-check-circle-outline"),
        ("paused", "暂停", "mdi-pause"),
        ("stopped", "停止", "mdi-stop"),
        ("error", "错误", "mdi-alert-circle-outline"),
    )
    # 下载器原生状态 → 分类（MP 会把状态归一成 downloading/completed/paused，
    # 想把「做种 / 停止 / 错误」分出来就必须直接读下载器原始状态）
    _RAW_BUCKET = {
        # qBittorrent
        "downloading": "downloading", "forceddl": "downloading", "stalleddl": "downloading",
        "queueddl": "downloading", "checkingdl": "downloading", "metadl": "downloading",
        "allocating": "downloading",
        "uploading": "seeding", "forcedup": "seeding", "stalledup": "seeding",
        "queuedup": "seeding", "checkingup": "seeding",
        "pauseddl": "paused", "pausedup": "paused",
        "stoppeddl": "stopped", "stoppedup": "stopped",
        "error": "error", "missingfiles": "error",
        # Transmission
        "downloading": "downloading", "download pending": "downloading",
        "seeding": "seeding", "seed pending": "seeding",
        "stopped": "paused",  # Transmission 只有 stopped，语义即暂停
        "isolated": "error",
    }

    # Transmission 的 status 可能是数字（RPC 原始值）或字符串
    _TR_STATUS = {0: "stopped", 1: "check pending", 2: "checking", 3: "download pending",
                  4: "downloading", 5: "seed pending", 6: "seeding"}


    # ------------------------------------------------- 插件页


    # ================= 前端筛选栏补丁（升级后一键恢复） =================


    _dl_cfg: List[Dict[str, Any]] = []
    _dl_cfg_ts: float = 0.0
    _DL_CFG_TTL = 60.0

    @classmethod
    def _ensure_dl_cfg(cls) -> None:
        """下载器清单带 TTL 缓存：MP 设置里新增/修改下载器后，最多 60 秒自动生效。

        历史问题：原先只在缓存为空时加载一次，用户新增下载器后插件一直拿旧清单，
        表现为「新下载器无法自动关联」，甚至用着已失效的连接参数。
        """
        if not cls._dl_cfg or (time.time() - float(cls._dl_cfg_ts or 0)) > cls._DL_CFG_TTL:
            cls._load_dl_cfg()

    @classmethod
    def _load_dl_cfg(cls) -> None:
        """从 MP 系统配置里读下载器连接信息（只在应用上下文里可用）。"""
        try:
            from app.db.systemconfig_oper import SystemConfigOper
            cfgs = SystemConfigOper().get('Downloaders') or []
            cls._dl_cfg = list(cfgs)
            cls._dl_cfg_ts = time.time()
            logger.info(f'【下载任务监控】已载入 {len(cls._dl_cfg)} 个下载器配置用于取添加日期')
        except Exception as err:  # noqa: BLE001
            cls._dl_cfg = []
            cls._dl_cfg_ts = time.time()
            logger.warning(f'【下载任务监控】读取下载器配置失败：{err}')

    @staticmethod
    def _cfg_get(cfg: Dict[str, Any], key: str) -> str:
        val = cfg.get(key)
        if not val:
            sub = cfg.get('config') or {}
            if isinstance(sub, dict):
                val = sub.get(key)
        return str(val or '')

    @classmethod
    def _fetch_dates(cls) -> Dict[str, int]:
        """纯 HTTP 直连下载器取添加时间。绝不走 MP 内部下载器对象，避免争锁拖死前端。"""
        import base64
        import urllib.error
        import urllib.parse
        import urllib.request

        cls._ensure_dl_cfg()
        out: Dict[str, int] = {}
        for cfg in list(cls._dl_cfg or []):
            if not isinstance(cfg, dict):
                continue
            typ = str(cfg.get('type') or '').lower()
            host = cls._cfg_get(cfg, 'host').rstrip('/')
            if not host:
                continue
            user = cls._cfg_get(cfg, 'username')
            pwd = cls._cfg_get(cfg, 'password')
            apikey = cls._cfg_get(cfg, 'apikey')
            try:
                if 'qb' in typ:
                    headers: Dict[str, str] = {}
                    if apikey:
                        headers['Authorization'] = 'Bearer ' + apikey
                    else:
                        body = urllib.parse.urlencode({'username': user, 'password': pwd}).encode()
                        login = urllib.request.urlopen(
                            urllib.request.Request(host + '/api/v2/auth/login', data=body), timeout=15)
                        cookie = (login.headers.get('set-cookie') or '').split(';')[0]
                        if cookie:
                            headers['Cookie'] = cookie
                    req = urllib.request.Request(host + '/api/v2/torrents/info', headers=headers)
                    items = json.loads(urllib.request.urlopen(req, timeout=40).read() or b'[]')
                    for it in items or []:
                        h = str(it.get('hash') or '').lower()
                        ao = it.get('added_on')
                        if h and ao:
                            out[h] = int(ao)
                elif 'tr' in typ:
                    headers = {}
                    if user or pwd:
                        token = base64.b64encode(f'{user}:{pwd}'.encode()).decode()
                        headers['Authorization'] = 'Basic ' + token
                    payload = json.dumps({'method': 'torrent-get',
                                          'arguments': {'fields': ['hashString', 'addedDate']}}).encode()
                    req = urllib.request.Request(host + '/transmission/rpc', data=payload,
                                                 headers=dict(headers))
                    try:
                        resp = urllib.request.urlopen(req, timeout=20)
                    except urllib.error.HTTPError as he:
                        sid = he.headers.get('X-Transmission-Session-Id') or ''
                        headers['X-Transmission-Session-Id'] = sid
                        req = urllib.request.Request(host + '/transmission/rpc', data=payload,
                                                     headers=headers)
                        resp = urllib.request.urlopen(req, timeout=40)
                    data = json.loads(resp.read() or b'{}')
                    for it in (data.get('arguments') or {}).get('torrents') or []:
                        h = str(it.get('hashString') or '').lower()
                        ad = it.get('addedDate')
                        if h and ad:
                            out[h] = int(ad)
            except Exception as err:  # noqa: BLE001
                logger.warning(f'【下载任务监控】取 {typ} 种子日期失败：{err}')
        return out

    @classmethod
    def _meta_refresh(cls) -> None:
        """写 /public/dm_meta.json（hash → 添加时间），前端免鉴权读取用于排序。"""
        try:
            if not cls._dl_cfg:
                cls._load_dl_cfg()
            dates = cls._fetch_dates()
            if dates:
                Path('/public/dm_meta.json').write_text(
                    json.dumps({'dates': dates, 'count': len(dates), 'ts': int(time.time())},
                               ensure_ascii=False), encoding='utf-8')
                logger.info(f'【下载任务监控】已更新 {len(dates)} 条种子添加时间')
        except Exception as err:  # noqa: BLE001
            logger.warning(f'【下载任务监控】写 dm_meta.json 失败：{err}')

    @classmethod
    def _meta_loop(cls) -> None:
        """后台定时刷新添加时间（纯 HTTP，不触碰 MP 下载器对象）。"""
        try:
            time.sleep(20)
        except Exception:  # noqa: BLE001
            return
        while True:
            try:
                cls._meta_refresh()
            except Exception as err:  # noqa: BLE001
                logger.debug(f'【下载任务监控】定时刷新日期失败：{err}')
            try:
                time.sleep(300)
            except Exception:  # noqa: BLE001
                return


    # ================= 独立下载管理页（不依附 MP 原生下载页）=================

    _tor_cache: Dict[str, Any] = {"ts": 0.0, "rows": []}
    _tor_lock = threading.Lock()

    @classmethod
    def _dl_endpoints(cls) -> List[Dict[str, Any]]:
        """整理下载器连接参数。纯 HTTP 直连，绝不触碰 MP 下载器对象（会争锁）。"""
        cls._ensure_dl_cfg()
        out: List[Dict[str, Any]] = []
        for cfg in list(cls._dl_cfg or []):
            if not isinstance(cfg, dict):
                continue
            typ = str(cfg.get("type") or "").lower()
            host = cls._cfg_get(cfg, "host").rstrip("/")
            if not host:
                logger.warning(f"【增强下载管理】下载器 {cfg.get('name')} 未配置 host，已跳过")
                continue
            if not host.startswith(("http://", "https://")):
                logger.warning(f"【增强下载管理】下载器 {cfg.get('name')} 的 host 不是完整地址（{host}），"
                               f"已跳过；请在 MP 设置里填 http://IP:端口")
                continue
            kind = "qb" if "qb" in typ else ("tr" if "tr" in typ else typ)
            out.append({
                "kind": kind,
                "name": str(cfg.get("name") or typ or kind),
                "host": host,
                "user": cls._cfg_get(cfg, "username"),
                "pwd": cls._cfg_get(cfg, "password"),
                "apikey": cls._cfg_get(cfg, "apikey"),
            })
        return out

    @staticmethod
    def _http(url: str, data: Optional[bytes] = None, headers: Optional[Dict[str, str]] = None,
              timeout: int = 30, method: Optional[str] = None) -> bytes:
        import urllib.request
        req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
        return urllib.request.urlopen(req, timeout=timeout).read()

    @classmethod
    def _qb_headers(cls, ep: Dict[str, Any]) -> Dict[str, str]:
        """qB 鉴权：首选 apikey（Bearer），否则账号登录拿 cookie。"""
        import urllib.parse
        import urllib.request
        if ep.get("apikey"):
            return {"Authorization": "Bearer " + str(ep["apikey"])}
        body = urllib.parse.urlencode({"username": ep.get("user") or "",
                                       "password": ep.get("pwd") or ""}).encode()
        req = urllib.request.Request(ep["host"] + "/api/v2/auth/login", data=body)
        resp = urllib.request.urlopen(req, timeout=15)
        resp.read()
        cookie = (resp.headers.get("set-cookie") or "").split(";")[0]
        return {"Cookie": cookie} if cookie else {}

    @classmethod
    def _qb_rows(cls, ep: Dict[str, Any]) -> List[Dict[str, Any]]:
        headers = cls._qb_headers(ep)
        raw = cls._http(ep["host"] + "/api/v2/torrents/info", headers=headers, timeout=45)
        items = json.loads(raw or b"[]") or []
        rows = []
        for it in items:
            state_raw = str(it.get("state") or "").lower()
            prog = float(it.get("progress") or 0) * 100
            if "error" in state_raw or "missing" in state_raw:
                state = "error"
            elif state_raw.startswith("paused") or state_raw.startswith("stopped"):
                state = "paused"
            elif state_raw.startswith(("uploading", "stalledup", "forcedup", "queuedup", "checkingup")):
                state = "seeding" if prog >= 99.9 else "completed"
            else:
                state = "completed" if prog >= 99.9 else "downloading"
            tags = [t.strip() for t in str(it.get("tags") or "").split(",") if t.strip()]
            rows.append({
                "hash": str(it.get("hash") or "").lower(),
                "name": str(it.get("name") or ""),
                "downloader": ep["name"],
                "state": state,
                "state_text": _QB_STATE.get(state_raw, state_raw or "未知"),
                "progress": round(prog, 2),
                "size": int(it.get("size") or 0),
                "dlspeed": int(it.get("dlspeed") or 0),
                "upspeed": int(it.get("upspeed") or 0),
                "ratio": round(float(it.get("ratio") or 0), 3),
                "added_on": int(it.get("added_on") or 0),
                "labels": tags,
                "save_path": str(it.get("save_path") or ""),
                "category": str(it.get("category") or ""),
                "error": "",
            })
        return rows

    @classmethod
    def _tr_rpc(cls, ep: Dict[str, Any], payload: Dict[str, Any],
                sid: str = "") -> Dict[str, Any]:
        import base64
        import urllib.error
        headers: Dict[str, str] = {"Content-Type": "application/json"}
        if ep.get("user") or ep.get("pwd"):
            headers["Authorization"] = "Basic " + base64.b64encode(
                f"{ep.get('user') or ''}:{ep.get('pwd') or ''}".encode()).decode()
        if sid:
            headers["X-Transmission-Session-Id"] = sid
        data = json.dumps(payload).encode()
        try:
            return json.loads(cls._http(ep["host"] + "/transmission/rpc", data=data,
                                        headers=headers, timeout=45) or b"{}")
        except urllib.error.HTTPError as he:
            new_sid = he.headers.get("X-Transmission-Session-Id") or ""
            if not new_sid:
                raise
            headers["X-Transmission-Session-Id"] = new_sid
            return json.loads(cls._http(ep["host"] + "/transmission/rpc", data=data,
                                        headers=headers, timeout=45) or b"{}")

    @classmethod
    def _tr_rows(cls, ep: Dict[str, Any]) -> List[Dict[str, Any]]:
        fields = ["hashString", "name", "status", "percentDone", "totalSize", "rateDownload",
                  "rateUpload", "uploadRatio", "addedDate", "labels", "downloadDir",
                  "errorString"]
        data = cls._tr_rpc(ep, {"method": "torrent-get", "arguments": {"fields": fields}})
        items = (data.get("arguments") or {}).get("torrents") or []
        rows = []
        for it in items:
            status = int(it.get("status") or 0)
            prog = float(it.get("percentDone") or 0) * 100
            err = str(it.get("errorString") or "")
            if status < 0 or (err and "no error" not in err.lower()):
                state = "error"
            elif status == 0:
                state = "paused"
            elif status in (5, 6):
                state = "seeding"
            elif prog >= 99.9:
                state = "completed"
            else:
                state = "downloading"
            rows.append({
                "hash": str(it.get("hashString") or "").lower(),
                "name": str(it.get("name") or ""),
                "downloader": ep["name"],
                "state": state,
                "state_text": _TR_STATE.get(str(it.get("status")), f"状态{status}"),
                "progress": round(prog, 2),
                "size": int(it.get("totalSize") or 0),
                "dlspeed": int(it.get("rateDownload") or 0),
                "upspeed": int(it.get("rateUpload") or 0),
                "ratio": round(float(it.get("uploadRatio") or 0), 3),
                "added_on": int(it.get("addedDate") or 0),
                "labels": [str(x) for x in (it.get("labels") or [])],
                "save_path": str(it.get("downloadDir") or ""),
                "category": "",
                "error": err if state == "error" else "",
            })
        return rows

    @classmethod
    def _fetch_rows(cls, force: bool = False) -> List[Dict[str, Any]]:
        """拉取全部下载器的全部任务（带 4 秒缓存，避免前端轮询打爆下载器）。"""
        rows = cls._fetch_rows_ex(force=force)[0]
        return rows

    @classmethod
    def _fetch_rows_ex(cls, force: bool = False) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """返回 (任务列表, 下载器状态清单)。下载器取失败也会出现在清单里并带错误信息。"""
        now = time.time()
        with cls._tor_lock:
            if not force and now - float(cls._tor_cache.get("ts") or 0) < 4:
                return (list(cls._tor_cache.get("rows") or []),
                        list(cls._tor_cache.get("dls") or []))
        rows: List[Dict[str, Any]] = []
        dls: List[Dict[str, Any]] = []
        for ep in cls._dl_endpoints():
            got = 0
            ok = True
            err_text = ""
            try:
                if ep["kind"] == "qb":
                    part = cls._qb_rows(ep)
                elif ep["kind"] == "tr":
                    part = cls._tr_rows(ep)
                else:
                    part = []
                rows.extend(part)
                got = len(part)
            except Exception as err:  # noqa: BLE001
                ok = False
                err_text = str(err)[:160]
                logger.warning(f"【增强下载管理】读取 {ep.get('name')} 任务失败：{err}")
            dls.append({"name": ep["name"], "kind": ep["kind"], "ok": ok,
                        "error": err_text, "count": got})
        with cls._tor_lock:
            cls._tor_cache = {"ts": time.time(), "rows": rows, "dls": dls}
        return rows, dls

    def api_torrents(self, force: bool = False) -> dict:
        """全部任务列表（含标签、添加时间、进度、速度），供独立页面渲染。"""
        rows, dls = self._fetch_rows_ex(force=bool(force))
        labels: Dict[str, int] = {}
        stats = {"all": len(rows), "downloading": 0, "seeding": 0, "paused": 0,
                 "completed": 0, "error": 0, "dlspeed": 0, "upspeed": 0}
        for r in rows:
            if r["state"] in stats:
                stats[r["state"]] += 1
            stats["dlspeed"] += r["dlspeed"]
            stats["upspeed"] += r["upspeed"]
            for lb in r["labels"]:
                labels[lb] = labels.get(lb, 0) + 1
        for r in rows:
            key = self._poster_key(r.get("name"))
            r["poster"] = DownloadMonitor._poster_cache.get(key, "") if key else ""
        return {"success": True, "count": len(rows), "rows": rows,
                "labels": sorted(labels.items(), key=lambda x: -x[1]),
                "downloaders": dls, "stats": stats, "ts": int(time.time())}

    def api_action(self, action: str = "", hashes: str = "", downloader: str = "",
                   delete_files: bool = False) -> dict:
        """暂停 / 开始 / 删除。hashes 用逗号分隔；downloader 留空则自动按 hash 定位。"""
        hs = [h.strip().lower() for h in str(hashes or "").split(",") if h.strip()]
        if not hs:
            return {"success": False, "message": "缺少 hashes"}
        if action not in ("pause", "resume", "delete"):
            return {"success": False, "message": f"不支持的操作：{action}"}
        # 建立 hash → 下载器 的映射（同时覆盖未指定 downloader 的情况）
        by_hash: Dict[str, Dict[str, Any]] = {}
        try:
            for r in self._fetch_rows():
                by_hash[r["hash"]] = r
        except Exception:  # noqa: BLE001
            pass
        eps = {ep["name"]: ep for ep in self._dl_endpoints()}
        groups: Dict[str, List[str]] = {}
        for h in hs:
            name = downloader
            if not name:
                row = by_hash.get(h) or {}
                name = str(row.get("downloader") or "")
            if not name and len(eps) == 1:
                name = next(iter(eps))
            if not name:
                continue
            groups.setdefault(name, []).append(h)
        done, errors = 0, []
        for name, group in groups.items():
            ep = eps.get(name)
            if not ep:
                errors.append(f"未知下载器 {name}")
                continue
            try:
                if ep["kind"] == "qb":
                    headers = self._qb_headers(ep)
                    headers["Content-Type"] = "application/x-www-form-urlencoded"
                    if action == "delete":
                        body = f"hashes={'|'.join(group)}&deleteFiles={'true' if delete_files else 'false'}"
                        self._http(ep["host"] + "/api/v2/torrents/delete", data=body.encode(),
                                   headers=headers, timeout=45)
                    else:
                        path = "/api/v2/torrents/pause" if action == "pause" else "/api/v2/torrents/resume"
                        self._http(ep["host"] + path, data=f"hashes={'|'.join(group)}".encode(),
                                   headers=headers, timeout=45)
                elif ep["kind"] == "tr":
                    method = {"pause": "torrent-stop", "resume": "torrent-start",
                              "delete": "torrent-remove"}[action]
                    args: Dict[str, Any] = {"ids": group}
                    if action == "delete":
                        args["delete-local-data"] = bool(delete_files)
                    res = self._tr_rpc(ep, {"method": method, "arguments": args})
                    if str(res.get("result")) != "success":
                        errors.append(f"{name}: {res.get('result')}")
                        continue
                done += len(group)
            except Exception as err:  # noqa: BLE001
                errors.append(f"{name}: {err}")
        with self._tor_lock:
            self._tor_cache = {"ts": 0.0, "rows": []}
        return {"success": not errors, "done": done, "errors": errors, "action": action}

    @staticmethod
    def get_page() -> Optional[List[dict]]:
        """Vue 联邦页已接管全部 UI；原生插件详情页不再渲染内容（抽象方法必须实现）。"""
        return None

    @staticmethod
    def get_render_mode() -> Tuple[str, str]:
        """使用 Vue 联邦组件渲染独立页面（产物在 frontend/dist/assets）。"""
        return "vue", "frontend/dist/assets"

    def get_sidebar_nav(self) -> List[Dict[str, Any]]:
        """在侧边栏「整理」分组加入「增强下载管理」入口。"""
        return [{
            "nav_key": "main",
            "title": "增强下载管理",
            "icon": "mdi-download-box",
            "section": "organize",
            "permission": "admin",
            "order": 20,
        }]

    def get_api(self) -> List[Dict[str, Any]]:
        """独立页所需的最小接口集：直连下载器的任务读写 + 封面补全。"""
        return [
            {"path": "/torrents", "endpoint": self.api_torrents, "methods": ["GET"],
             "auth": "bear",
             "summary": "全部下载任务",
             "description": "纯 HTTP 直连 qB / Transmission，返回含标签、添加时间、进度、速度的统一列表"},
            {"path": "/action", "endpoint": self.api_action, "methods": ["GET", "POST"],
             "auth": "bear",
             "summary": "任务操作",
             "description": "action=pause|resume|delete，hashes 逗号分隔，delete_files 是否删文件"},
            {"path": "/posters", "endpoint": self.api_posters, "methods": ["GET"],
             "auth": "bear",
             "summary": "封面缓存统计"},
            {"path": "/fill_posters", "endpoint": self.api_fill_posters, "methods": ["POST"],
             "auth": "bear",
             "summary": "补全全部任务封面",
             "description": "把当前全部任务的标题入队，由后台线程限速查询 TMDB 海报"},
            {"path": "/site", "endpoint": self.api_site, "methods": ["GET"],
             "auth": "bear",
             "summary": "PT 站点数据",
             "description": "自读 MP siteuserdata：全站汇总、各站累计/今日/做种/魔力、近 7 日上传下载趋势"},
            {"path": "/hourly", "endpoint": self.api_hourly, "methods": ["GET"],
             "auth": "bear",
             "summary": "小时流量增量",
             "description": "本地小时快照做差得到的 24 小时上传/下载增量；day 缺省今天，site 传域名只看单站"},
        ]

    # ---------- PT 站点数据（B：自读 MP 的 siteuserdata，不依赖 PT 数据统计插件） ----------
    # ---------- 小时流量：本地采样 + 相邻小时做差（参考 PT 数据统计的做法） ----------
    HOURLY_FILE = Path("/config/plugins/downloadmonitor/hourly.json")
    HOURLY_KEEP_DAYS = 40

    def _hourly_load(self) -> Dict[str, Any]:
        """读本地小时快照：{日期: {小时: {域名: [累计上传, 累计下载]}}}。"""
        try:
            if self.HOURLY_FILE.exists():
                data = json.loads(self.HOURLY_FILE.read_text("utf-8") or "{}")
                return data if isinstance(data, dict) else {}
        except Exception as exc:  # noqa: BLE001
            logger.warn(f"【下载监控】小时快照读取失败：{exc}")
        return {}

    def _hourly_save(self, data: Dict[str, Any]) -> None:
        try:
            self.HOURLY_FILE.parent.mkdir(parents=True, exist_ok=True)
            keep = sorted(data.keys())[-self.HOURLY_KEEP_DAYS:]
            self.HOURLY_FILE.write_text(
                json.dumps({k: data[k] for k in keep}, ensure_ascii=False), "utf-8"
            )
        except Exception as exc:  # noqa: BLE001
            logger.warn(f"【下载监控】小时快照写入失败：{exc}")

    def get_service(self) -> List[Dict[str, Any]]:
        """定时小时采样（与 PT 数据统计同一思路：持续积累累计值快照）。

        PT 的做法是挂在 EventType.SiteRefreshed 事件上复制 MP 的刷新结果；
        MP 的 eventmanager 只支持同步处理器，而本站点查询是 async，
        因此这里改用 Cron 定时任务，每 20 分钟采一版，
        效果等价且不依赖 MP 刷新节奏。
        """
        if not self.get_state():
            return []
        try:
            return [{
                "id": "DownloadMonitor.Hourly",
                "name": "下载监控·小时流量采样",
                "trigger": CronTrigger.from_crontab("*/20 * * * *", timezone=settings.TZ),
                "func": self.hourly_snapshot,
                "kwargs": {},
            }]
        except Exception as exc:  # noqa: BLE001
            logger.error(f"DownloadMonitor 注册小时采样任务失败：{exc}")
            return []

    def hourly_snapshot(self) -> None:
        """定时任务入口（APScheduler 线程池内同步执行）。"""
        try:
            import asyncio
            asyncio.run(self._hourly_snapshot_async())
        except Exception as exc:  # noqa: BLE001
            logger.warn(f"DownloadMonitor 小时采样任务失败：{exc}")

    async def _hourly_snapshot_async(self) -> None:
        """取每站最新一条累计值，按当前小时存快照。"""
        from datetime import timedelta as _td
        today = datetime.now().date()
        days = [(today - _td(days=i)).isoformat() for i in range(1, -1, -1)]
        by_day = await DownloadMonitor._site_rows_by_day(days)
        latest: Dict[str, Dict[str, Any]] = {}
        for _d in days:                       # 旧 → 新，新值覆盖旧值
            for _r in by_day.get(_d) or []:
                latest[_r.get("domain") or ""] = _r
        rows = [v for k, v in latest.items() if k]
        if rows:
            self._hourly_capture(rows)
            logger.debug(f"DownloadMonitor 小时采样：{len(rows)} 个站点")

    def _hourly_capture(self, rows: List[Dict[str, Any]]) -> None:
        """把各站当前累计值按「日期+小时」存一份；同一小时内多次调用只保留最后一次读数。"""
        if not rows:
            return
        now = datetime.now()
        day, hour = now.strftime("%Y-%m-%d"), now.strftime("%H")
        cells: Dict[str, List[int]] = {}
        for r in rows:
            domain = (r.get("domain") or "").strip()
            if not domain:
                continue
            try:
                cells[domain] = [int(r.get("upload") or 0), int(r.get("download") or 0)]
            except (TypeError, ValueError):
                continue
        if not cells:
            return
        data = self._hourly_load()
        data.setdefault(day, {})[hour] = cells
        self._hourly_save(data)

    def _hourly_series(self, day: str, domain: str = "") -> Dict[str, Any]:
        """把小时快照转成 24 个小时增量桶。

        规则（与 PT 数据统计一致）：
        - 相邻小时的累计值之差 = 该小时流量
        - 当天第一个有快照的小时没有前值，记 0（不与前一天相减，避免把整夜增量算进来）
        - 累计值回退（站点重算）时差额记 0，不出现负数
        """
        data = self._hourly_load()
        day_bucket = data.get(day) or {}
        up = [0.0] * 24
        down = [0.0] * 24
        prev: Dict[str, Tuple[int, int]] = {}
        sampled = sorted(day_bucket.keys())
        for hh in sampled:
            cells = day_bucket.get(hh) or {}
            if not isinstance(cells, dict):
                continue
            try:
                idx = int(hh)
            except (TypeError, ValueError):
                continue
            if idx < 0 or idx > 23:
                continue
            for dom, pair in cells.items():
                try:
                    cur_up, cur_down = int(pair[0]), int(pair[1])
                except (TypeError, ValueError, IndexError):
                    continue
                last = prev.get(dom)
                if last is not None:
                    d_up = max(0, cur_up - last[0])
                    d_down = max(0, cur_down - last[1])
                    if not domain or dom == domain:
                        up[idx] += d_up / 1073741824
                        down[idx] += d_down / 1073741824
                prev[dom] = (cur_up, cur_down)
        return {
            "day": day,
            "site": domain,
            "sampled": sampled,
            "hours": [
                {"hour": f"{h:02d}:00", "up": round(up[h], 3), "down": round(down[h], 3)}
                for h in range(24)
            ],
        }

    async def api_hourly(self, day: str = "", site: str = "") -> dict:
        """按小时的流量增量。day 缺省为今天；site 传站点域名则只算该站。

        刚过零点时当天可能只有 1 个采样点（做差全是 0），「日」视图会整块空白。
        因此在指定日期没有任何采样时，自动回退到最近 7 天内有采样的一天，
        并把真正使用的日期放在 day 字段、原始请求日放在 requestedDay。
        """
        from datetime import date as _date, timedelta as _td

        target = (day or "").strip() or datetime.now().strftime("%Y-%m-%d")
        site_key = (site or "").strip()
        data = self._hourly_series(target, site_key)
        requested = str(data.get("day") or target)
        # 判据是「有非零流量」而不是「有采样」：刚过零点当天只有 1 个采样点时，
        # 做差全部为 0，图表照样空白，必须继续往前回退。
        def _has_flow(d: Dict[str, Any]) -> bool:
            for item in d.get("hours") or []:
                if (item.get("up") or 0) > 0 or (item.get("down") or 0) > 0:
                    return True
            return False

        if _has_flow(data):
            return {"success": True, **data}
        try:
            base = _date.fromisoformat(requested)
        except (TypeError, ValueError):
            base = _date.today()
        for back in range(1, 8):
            alt = (base - _td(days=back)).isoformat()
            alt_data = self._hourly_series(alt, site_key)
            if _has_flow(alt_data):
                alt_data["requestedDay"] = requested
                alt_data["fallback"] = True
                logger.info(f"【下载监控】{requested} 无小时采样，回退到 {alt}")
                return {"success": True, **alt_data}
        return {"success": True, **data}

    @staticmethod
    async def _site_rows_by_day(days: List[str]) -> Dict[str, List[Dict[str, Any]]]:
        """按天读取站点数据：同域名取当天最新一条，跳过 err_msg 非空的失败记录。"""
        from app.db import async_session_scope
        from app.db.models.siteuserdata import SiteUserData
        from sqlalchemy import select

        buckets: Dict[str, Dict[str, Dict[str, Any]]] = {}
        async with async_session_scope() as session:
            result = await session.execute(
                select(SiteUserData).where(SiteUserData.updated_day.in_(days))
            )
            for row in result.scalars().all():
                if not row.domain or (row.err_msg or "").strip():
                    continue
                day = row.updated_day or ""
                bucket = buckets.setdefault(day, {})
                current = bucket.get(row.domain)
                if current is None or (row.updated_time or "") >= (current.get("updated_time") or ""):
                    bucket[row.domain] = {
                        "domain": row.domain,
                        "name": row.name or row.domain,
                        "upload": int(row.upload or 0),
                        "download": int(row.download or 0),
                        "ratio": row.ratio,
                        "bonus": row.bonus,
                        "seeding": int(row.seeding or 0),
                        "seeding_size": int(row.seeding_size or 0),
                        "seeding_info": list(row.seeding_info or []),
                        "updated_time": row.updated_time or "",
                    }
        return {day: list(items.values()) for day, items in buckets.items()}

    async def api_site(self, days: int = 7) -> dict:
        """PT 站点数据：全站汇总 + 各站明细 + 近 N 日上传/下载趋势（N=7/14/30）。

        - 今日增量 = 最近两个有数据的日期之间累计值之差（负值归零，兼容站点重算）
        - 重名站点：名称相同且上传/下载/今日增量完全一致时只保留靠前的一条
        """
        from datetime import date, datetime, timedelta

        today = date.today()
        try:
            span = int(days)
        except (TypeError, ValueError):
            span = 7
        span = min(max(span, 7), 30)          # 只允许 7~30 天，默认 7
        fetch_days = [(today - timedelta(days=i)).isoformat() for i in range(span, -1, -1)]
        try:
            by_day = await DownloadMonitor._site_rows_by_day(fetch_days)
        except Exception as exc:  # noqa: BLE001
            logger.error(f"DownloadMonitor 读取站点数据失败: {exc}")
            return {"success": False, "message": f"读取站点数据失败：{exc}"}

        # 小时采样：取每站最新一条累计值，按当前小时存快照（前端轮询时持续积累）
        try:
            _latest: Dict[str, Dict[str, Any]] = {}
            for _d in fetch_days:            # 旧 → 新，新值覆盖旧值
                for _r in by_day.get(_d) or []:
                    _latest[_r.get("domain") or ""] = _r
            self._hourly_capture([v for k, v in _latest.items() if k])
        except Exception as _exc:  # noqa: BLE001
            logger.warn(f"【下载监控】小时采样失败：{_exc}")

        have = [d for d in fetch_days if by_day.get(d)]
        cur_day = max(have) if have else today.isoformat()
        prev_day = sorted([d for d in have if d < cur_day])[-1] if len(have) > 1 else ""
        # 关键修复：不能只取「最新一天」的站点列表。
        # MP 是分批刷新站点用户数据的，刚过零点时新一天只有少数站点刷新过
        # （实测 12-05 00:09 只有 2 个站，其余 11 个还停在 12-04），
        # 若按 cur_day 取整表，站点列表会从 13 骤降到 2。
        # 正确做法：以每站自己最新的一条为 current，其前一条为 prev。
        hist_by_domain: Dict[str, List[Dict[str, Any]]] = {}
        for day in fetch_days:                       # 旧 → 新，后者覆盖前者
            for r in by_day.get(day) or []:
                hist_by_domain.setdefault(r["domain"], []).append(r)
        current_rows: List[Dict[str, Any]] = []
        prev_map: Dict[str, Dict[str, Any]] = {}
        for _dom, _lst in hist_by_domain.items():
            current_rows.append(_lst[-1])
            if len(_lst) > 1:
                prev_map[_dom] = _lst[-2]

        sites: List[Dict[str, Any]] = []
        for row in sorted(current_rows, key=lambda x: x["domain"]):
            prev = prev_map.get(row["domain"]) or {}
            sites.append({
                "domain": row["domain"],
                "name": row["name"],
                "up": row["upload"],
                "down": row["download"],
                "today_up": max(row["upload"] - int(prev.get("upload") or 0), 0) if prev else 0,
                "today_down": max(row["download"] - int(prev.get("download") or 0), 0) if prev else 0,
                "ratio": row["ratio"],
                "bonus": row["bonus"],
                "seeding": row["seeding"],
                "seeding_size": row["seeding_size"],
                "seeding_info": row.get("seeding_info") or [],
                "est_hourly": None,
                "seed_points": None,
            })

        # 重名且数据完全相同 → 只留靠前的
        seen: Dict[str, tuple] = {}
        deduped: List[Dict[str, Any]] = []
        for item in sites:
            signature = (item["up"], item["down"], item["today_up"], item["today_down"])
            if seen.get(item["name"]) == signature:
                continue
            seen[item["name"]] = signature
            deduped.append(item)

        total_up = sum(x["up"] for x in deduped)
        total_down = sum(x["down"] for x in deduped)
        summary = {
            "up": total_up,
            "down": total_down,
            "today_up": sum(x["today_up"] for x in deduped),
            "today_down": sum(x["today_down"] for x in deduped),
            "seeding": sum(x["seeding"] for x in deduped),
            "seeding_size": sum(x["seeding_size"] for x in deduped),
            "sites": len(deduped),
            "ratio": round(total_up / total_down, 3) if total_down else None,
        }

        # 近 N 日趋势：按站点分别求差再汇总
        # 关键：不能「全站累计求和后做差」——站点是陆续加入的，新站首次出现那天
        # 其全部历史累计会被算成当日增量，形成假巨峰（30 天视图尤其明显）。
        # 正确做法：只有同一站点在相邻两天都有数据时才计入增量，新站首日跳过。
        week_days = [(today - timedelta(days=i)).isoformat() for i in range(span, -1, -1)]
        labels: List[str] = []
        up_series: List[float] = []
        down_series: List[float] = []
        for index in range(1, len(week_days)):
            day, prev_day = week_days[index], week_days[index - 1]
            cur_rows = {r["domain"]: r for r in (by_day.get(day) or [])}
            prev_rows = {r["domain"]: r for r in (by_day.get(prev_day) or [])}
            up_delta = 0
            down_delta = 0
            for domain, cur in cur_rows.items():
                prev = prev_rows.get(domain)
                if not prev:
                    continue          # 新站首日：不计增量，避免假峰
                up_delta += max(int(cur["upload"]) - int(prev["upload"]), 0)
                down_delta += max(int(cur["download"]) - int(prev["download"]), 0)
            labels.append(day[5:].replace("-", "/"))
            up_series.append(round(up_delta / 1073741824, 2))
            down_series.append(round(down_delta / 1073741824, 2))

        # 各站点逐日增量（折线图按站点画多条线，颜色与站点圆点一致）
        per_site: Dict[str, Dict[str, tuple]] = {}
        for day in week_days:
            for row in by_day.get(day) or []:
                per_site.setdefault(row["name"], {})[day] = (row["upload"], row["download"])
        series: List[Dict[str, Any]] = []
        for site_name, day_map in per_site.items():
            up_values: List[float] = []
            down_values: List[float] = []
            for index in range(1, len(week_days)):
                day, prev_day_ = week_days[index], week_days[index - 1]
                current = day_map.get(day)
                if not current:
                    up_values.append(0.0)
                    down_values.append(0.0)
                    continue
                previous = day_map.get(prev_day_) or current
                up_values.append(round(max(current[0] - previous[0], 0) / 1073741824, 2))
                down_values.append(round(max(current[1] - previous[1], 0) / 1073741824, 2))
            if any(up_values) or any(down_values):
                series.append({"name": site_name, "up": up_values, "down": down_values})
        series.sort(key=lambda x: sum(x["up"]) + sum(x["down"]), reverse=True)

        # 做种分布：按「该种子的做种人数」分桶，统计种子条数与总体积（GB）
        # seeding_info 每项为 (做种人数, 种子大小)，取自 MP 的 siteuserdata
        seed_buckets = [("1", 1, 1), ("2", 2, 2), ("3-5", 3, 5), ("6-10", 6, 10),
                        ("11-20", 11, 20), ("21-50", 21, 50), ("50+", 51, 10 ** 9)]
        seed_dist: List[Dict[str, Any]] = []
        for label, low, high in seed_buckets:
            count = 0
            size_total = 0
            for site in deduped:
                for pair in site.get("seeding_info") or []:
                    try:
                        seeders, torrent_size = int(pair[0]), int(pair[1])
                    except (TypeError, ValueError, IndexError):
                        continue
                    if low <= seeders <= high:
                        count += 1
                        size_total += max(torrent_size, 0)
            seed_dist.append({
                "label": label,
                "count": count,
                "size": round(size_total / 1073741824, 2),
            })

        # 做种散点：按站点分组，每个点 = [做种人数, 该种子体积 GB]
        # 前端用站点色区分（与站点明细圆点、折线颜色一致）
        seed_scatter: List[Dict[str, Any]] = []
        for site in deduped:
            points: List[List[float]] = []
            for pair in site.get("seeding_info") or []:
                try:
                    seeders, torrent_size = int(pair[0]), int(pair[1])
                except (TypeError, ValueError, IndexError):
                    continue
                points.append([seeders, round(max(torrent_size, 0) / 1073741824, 3)])
            if points:
                points.sort(key=lambda p: p[0])
                seed_scatter.append({"name": site["name"], "points": points})

        # 历史流量：按站点分别给每日「累计」上传/下载（GB），前端画多条彩色曲线
        history_total_up: List[float] = []
        history_total_down: List[float] = []
        for day in week_days:
            day_rows = by_day.get(day) or []
            history_total_up.append(round(sum(int(r["upload"]) for r in day_rows) / 1073741824, 2))
            history_total_down.append(round(sum(int(r["download"]) for r in day_rows) / 1073741824, 2))
        history_up, history_down = history_total_up, history_total_down
        history_sites: List[Dict[str, Any]] = []
        for site_name, day_map in per_site.items():
            up_list: List[float] = []
            down_list: List[float] = []
            for day in week_days:
                cur = day_map.get(day)
                up_list.append(round((cur[0] if cur else 0) / 1073741824, 2))
                down_list.append(round((cur[1] if cur else 0) / 1073741824, 2))
            if any(up_list) or any(down_list):
                history_sites.append({"name": site_name, "up": up_list, "down": down_list})
        history_sites.sort(key=lambda x: sum(x["up"]) + sum(x["down"]), reverse=True)

        deduped.sort(key=lambda x: (x["today_up"] + x["today_down"], x["up"]), reverse=True)
        return {
            "success": True,
            "updated": datetime.now().strftime("%H:%M:%S"),
            "day": cur_day,
            "prev_day": prev_day,
            "summary": summary,
            "sites": deduped,
            "range": span,
            "week": {"days": labels, "up": up_series, "down": down_series, "sites": series},
            "seed_dist": seed_dist,
            "seed_scatter": seed_scatter,
            "history": {
                # 必须与 up/down 等长：up/down 按 week_days（含今天，span+1 项）生成，
                # 而 labels 是 week_days[1:]（span 项，增量序列用），直接用会整体错位一天
                "days": [d[5:].replace("-", "/") for d in week_days],
                "up": history_up,
                "down": history_down,
                "sites": history_sites,
            },
        }

    def api_posters(self) -> dict:
        """封面缓存统计。"""
        stats = self._poster_stats()
        stats.update({"success": True, "enabled": bool(DownloadMonitor._poster_on),
                      "running": bool(DownloadMonitor._poster_started)})
        return stats

    def api_fill_posters(self) -> dict:
        """把当前全部任务标题入队，交给后台线程补封面。"""
        rows = self._cached_rows()
        added = 0
        with DownloadMonitor._poster_lock:
            for row in rows:
                key = self._poster_key(row.get("title") or row.get("name"))
                if key and key not in DownloadMonitor._poster_cache:
                    if key not in DownloadMonitor._poster_pending:
                        DownloadMonitor._poster_pending.add(key)
                        added += 1
        self._poster_start()
        return {"success": True, "queued": added, "pending": len(DownloadMonitor._poster_pending),
                "message": f"已入队 {added} 个待查标题，后台会限速补全"}


    def get_dashboard_meta(self) -> Optional[List[Dict[str, str]]]:
        """注册首页仪表板条目。"""
        if not self._enabled:
            return []
        return [{"key": "downloadmonitor", "name": "下载任务监控"}]

    def get_dashboard(
        self, key: str = "", **kwargs: Any
    ) -> Optional[Tuple[Dict[str, Any], Dict[str, Any], Optional[List[Dict[str, Any]]]]]:
        """首页仪表板：任务概览卡片 + 正在下载的 TOP5。"""
        if not self._enabled:
            return None
        cols = {"cols": 12, "md": 6}
        # rows：仪表盘网格初始行高（MP 每行 16px）。内容较高，给足高度避免与下方插件重叠
        attrs = {"refresh": max(int(self._interval), 15), "title": "下载任务监控", "rows": 20}
        rows = self._cached_rows()
        if not rows:
            return cols, attrs, [
                {"component": "VAlert",
                 "props": {"type": "info", "variant": "tonal",
                           "text": "暂无任务，或下载器未连接。点插件页的「打开监控面板」查看详情。"}}
            ]

        total = len(rows)
        downloading = sum(1 for r in rows if "下载" in str(r.get("state", "")))
        seeding = sum(1 for r in rows if "做种" in str(r.get("state", "")))
        paused = sum(1 for r in rows
                     if "暂停" in str(r.get("state", "")) or "停止" in str(r.get("state", "")))
        finished = sum(1 for r in rows if float(r.get("progress") or 0) >= 100)
        upspeed = sum(int(r.get("upspeed") or 0) for r in rows)
        dlspeed = sum(int(r.get("dlspeed") or 0) for r in rows)

        cards = [
            {"component": "VRow", "content": [
                self._stat_card("任务总数", str(total), "mdi-database", 4, 2),
                self._stat_card("下载中", str(downloading), "mdi-download", 4, 2),
                self._stat_card("做种中", str(seeding), "mdi-upload", 4, 2),
                self._stat_card("已完成", str(finished), "mdi-check-circle-outline", 4, 2),
                self._stat_card("总下载速度", self._fmt_speed(dlspeed), "mdi-speedometer", 4, 2),
                self._stat_card("总上传速度", self._fmt_speed(upspeed), "mdi-cloud-upload", 4, 2),
            ]},
        ]

        active = [r for r in rows if int(r.get("dlspeed") or 0) > 0]
        if not active:
            active = [r for r in rows if float(r.get("progress") or 0) < 100]
        active.sort(key=lambda r: (int(r.get("dlspeed") or 0), float(r.get("progress") or 0)),
                    reverse=True)
        top = active[:5]
        if top:
            lines: List[dict] = [
                {"component": "div",
                 "props": {"class": "text-subtitle-2 font-weight-bold mt-3 mb-1"},
                 "text": "正在下载 TOP5"},
            ]
            for r in top:
                name = str(r.get("name") or "")
                if len(name) > 46:
                    name = name[:46] + "…"
                lines.append({
                    "component": "div",
                    "props": {"class": "text-caption text-medium-emphasis d-flex"},
                    "content": [
                        {"component": "span", "props": {"class": "flex-grow-1", "style": "min-width:0"},
                         "text": name},
                        {"component": "span", "props": {"class": "ms-2"},
                         "text": f"{float(r.get('progress') or 0):.1f}%  {self._fmt_speed(r.get('dlspeed'))}"},
                    ],
                })
            cards.append({"component": "div", "content": lines})

        paused_text = f" ｜ 暂停 {paused} 个" if paused else ""
        cards.append({
            "component": "div",
            "props": {"class": "text-caption text-medium-emphasis mt-2"},
            "text": f"刷新间隔 {self._interval} 秒 ｜ 数据来自 {len({r.get('downloader') for r in rows})} 个下载器"
                    + paused_text,
        })
        return cols, attrs, cards

    def _cached_rows(self) -> List[dict]:
        """仪表板渲染期内复用短时缓存，避免每次刷新都打一遍下载器。"""
        cls = DownloadMonitor
        now = time.time()
        if cls._cache is not None and (now - cls._cache_ts) < max(5, self._interval):
            return cls._cache
        try:
            rows, _errs = self._collect()
        except Exception as err:  # noqa: BLE001
            logger.error(f"下载任务监控：仪表板采集失败 {err}")
            return []
        cls._cache, cls._cache_ts = rows, now
        return rows

    @staticmethod
    def _stat_card(title: str, value: str, icon: str, cols: int, md: int) -> Dict[str, Any]:
        return {
            "component": "VCol",
            "props": {"cols": cols, "md": md},
            "content": [
                {"component": "VCard", "props": {"variant": "tonal"},
                 "content": [
                     {"component": "VCardText", "props": {"class": "d-flex align-center"},
                      "content": [
                          {"component": "VIcon",
                           "props": {"icon": icon, "size": 30, "class": "me-3", "color": "primary"}},
                          {"component": "div", "content": [
                              {"component": "div",
                               "props": {"class": "text-caption text-medium-emphasis"},
                               "text": title},
                              {"component": "div",
                               "props": {"class": "text-h6 font-weight-bold"},
                               "text": value},
                          ]},
                      ]},
                 ]},
            ],
        }

    @staticmethod
    def _fmt_speed(value: Any) -> str:
        try:
            n = float(value or 0)
        except Exception:
            n = 0.0
        for unit in ("B/s", "KB/s", "MB/s", "GB/s"):
            if n < 1024 or unit == "GB/s":
                return (f"{n:.0f} {unit}" if unit == "B/s" else f"{n:.2f} {unit}")
            n /= 1024.0
        return f"{n:.2f} GB/s"

    # ------------------------------------------------------------------ 采集
    def _collect(self) -> Tuple[List[dict], List[str]]:
        errors: List[str] = []
        rows: List[dict] = []
        try:
            services = DownloaderHelper().get_services(name_filters=self._downloaders or None) or {}
        except Exception as err:  # noqa: BLE001
            logger.error(f"下载任务监控：获取下载器服务失败 {err}")
            return [], [f"读取下载器失败：{err}"]

        for name, service in services.items():
            instance = getattr(service, "instance", None)
            if instance is None:
                errors.append(f"{name}：未就绪")
                continue
            is_tr = getattr(instance, "trc", None) is not None
            try:
                result = instance.get_torrents()
            except Exception as err:  # noqa: BLE001
                errors.append(f"{name}：{err}")
                logger.error(f"下载任务监控：读取 {name} 任务失败 {err}")
                continue
            if isinstance(result, tuple):
                torrents, error = (result + (False,))[:2]
            else:
                torrents, error = result, False
            if error:
                errors.append(f"{name}：查询失败")
                continue
            seq = 0
            for torrent in torrents or []:
                seq += 1
                try:
                    rows.append(self._norm(torrent, name, is_tr, seq))
                except Exception as err:  # noqa: BLE001
                    logger.debug(f"下载任务监控：任务解析跳过 {err}")
        return rows, errors

    def _norm(self, torrent: Any, downloader: str, is_tr: bool, seq: int) -> dict:
        """把 qB / TR 的任务对象归一化成统一字典。"""
        progress_raw = _g(torrent, "progress", "percent_done", "percentDone", default=0) or 0
        try:
            progress = float(progress_raw)
        except Exception:
            progress = 0.0
        if progress <= 1.0:
            progress *= 100.0

        size = _g(torrent, "size", "size_when_done", "sizeWhenDone", "total_size", default=0) or 0
        total_size = _g(torrent, "total_size", "totalSize", "size_when_done", default=size) or size

        state_raw = _g(torrent, "state", "status", default="") or ""
        state_text = str(state_raw)
        table = _TR_STATE if is_tr else _QB_STATE
        state_cn = table.get(state_text.lower(), state_text)

        eta_raw = _g(torrent, "eta", default=None)
        try:
            eta = int(eta_raw) if eta_raw is not None else None
        except Exception:
            eta = None

        ratio = _g(torrent, "ratio", "upload_ratio", "uploadRatio", default=0)
        try:
            ratio = float(ratio)
        except Exception:
            ratio = 0.0

        popularity = _g(torrent, "popularity", default=None)
        try:
            popularity = float(popularity) if popularity is not None else None
        except Exception:
            popularity = None

        labels = _g(torrent, "tags", "labels", default="") or ""
        if isinstance(labels, (list, tuple)):
            labels = ", ".join(str(x) for x in labels if x)

        added = _to_ts(_g(torrent, "added_on", "added_date", "addedDate", default=None))

        upspeed = _g(torrent, "upspeed", "up_speed", "rate_upload", "rateUpload", default=0) or 0
        dlspeed = _g(torrent, "dlspeed", "dl_speed", "rate_download", "rateDownload", default=0) or 0
        uploaded = _g(torrent, "uploaded", "uploaded_ever", "uploadedEver", default=0) or 0
        downloaded = _g(torrent, "downloaded", "downloaded_ever", "downloadedEver", default=0) or 0

        category = _g(torrent, "category", default="") or ""
        if not category and is_tr and labels:
            category = str(labels).split(",")[0].strip()

        return {
            "seq": seq,
            "downloader": downloader,
            "hash": str(_g(torrent, "hash", "hash_string", "hashString", default="") or ""),
            "name": str(_g(torrent, "name", default="") or ""),
            "progress": round(progress, 1),
            "size": int(size),
            "total_size": int(total_size),
            "save_path": str(_g(torrent, "save_path", "download_dir", "downloadDir", default="") or ""),
            "added": added or 0,
            "added_text": (datetime.fromtimestamp(added).strftime("%Y-%m-%d %H:%M")
                           if added else ""),
            "state": state_cn,
            "state_raw": state_text,
            "eta": eta,
            "eta_text": self._fmt_eta(eta),
            "ratio": round(ratio, 2),
            "popularity": (round(popularity, 3) if popularity is not None else None),
            "category": str(category),
            "tags": str(labels),
            "upspeed": int(upspeed),
            "dlspeed": int(dlspeed),
            "uploaded": int(uploaded),
            "downloaded": int(downloaded),
        }

    @staticmethod
    def _fmt_eta(eta: Optional[int]) -> str:
        if eta is None or eta < 0 or eta >= 8640000:
            return "—"
        if eta == 0:
            return "0秒"
        days, rem = divmod(int(eta), 86400)
        hours, rem = divmod(rem, 3600)
        minutes, seconds = divmod(rem, 60)
        parts = []
        if days:
            parts.append(f"{days}天")
        if hours:
            parts.append(f"{hours}小时")
        if minutes and not days:
            parts.append(f"{minutes}分")
        if not parts:
            parts.append(f"{seconds}秒")
        return "".join(parts)

    # ------------------------------------------------------------------ 面板 HTML
