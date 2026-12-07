import re
import time
from urllib.parse import quote
import xml.sax.saxutils as saxutils
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event
from typing import Any, Dict, List, Optional, Tuple

import pytz
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from fastapi import Query

from app import schemas
from app.plugins import _PluginBase
from app.schemas import DiscoverSourceEventData
from app.schemas.types import ChainEventType, NotificationType
from app.sdk.config import settings
from app.sdk.events import eventmanager, Event as MpEvent
from app.sdk.logging import logger
from app.sdk.network import RequestUtils


class JavDBScraper(_PluginBase):
    """通过 JavDB 为已下载影片补全封面与元数据。"""

    plugin_name = "JavDB刮削"
    plugin_desc = "按番号从 JavDB 补全已下载影片的封面与元数据，支持三种写入模式、自定义定时与通知。"
    plugin_icon = "https://raw.githubusercontent.com/jxxghp/MoviePilot-Plugins/main/icons/scraper.png"
    plugin_version = "1.1.0"
    plugin_author = "虾虾"
    author_url = "https://github.com/meeryang"
    plugin_config_prefix = "javdbscraper_"
    plugin_order = 21
    user_level = 1

    # 视频后缀
    _VIDEO_EXT = {".mp4", ".mkv", ".avi", ".wmv", ".mov", ".ts", ".m2ts", ".rmvb", ".flv", ".iso", ".strm"}
    # 番号正则：带分隔符（优先级高）
    _RE_SEP_NUM = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{2,6})[-_ ](\d{2,5})(?![0-9])")
    # 番号正则：无分隔符（次选）
    _RE_PLAIN_NUM = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{2,6})(\d{2,5})(?![0-9])")
    # FC2 特例
    _RE_FC2 = re.compile(r"FC2[-_ ]?(?:PPV[-_ ]?)?(\d{6,7})", re.I)
    # 误匹配黑名单（分辨率、编码、容器、站点名等）
    _BAD_WORDS = {
        "x264", "x265", "h264", "h265", "hevc", "avc", "mpeg", "aac", "ac3", "dts", "flac",
        "1080p", "720p", "480p", "2160p", "4k", "8k", "uhd", "fhd", "hdr", "dv", "remux",
        "bluray", "blu", "ray", "webrip", "webdl", "web", "dl", "hdtv", "dvdrip", "hdrip",
        "chs", "cht", "gb", "big5", "sub", "subs", "ass", "srt", "ssa", "mp4", "mkv", "avi",
        "wmv", "mov", "rmvb", "flv", "iso", "strm", "part", "vol", "cd1", "cd2", "disc",
        "ep", "eps", "sp", "sps", "uncensored", "leak", "fhd", "hd", "sd", "www", "com",
        "net", "org", "cc", "tv", "jav", "javdb", "bus", "pw", "xyz", "top", "me",
        "hjd", "fps", "bit", "kbps", "mbps", "ch", "audio", "video", "hq", "xvid", "divx",
        "hhd", "hhb", "999", "npx", "hhd800", "javlibrary", "sukebei", "torrent", "rss",
    }

    # 目录候选：这些父目录下的子目录才展开到第二层
    _EXPAND_PARENTS = {
        "downloads", "download", "library", "lib", "video", "videos", "movie",
        "movies", "tv", "tvshows", "av", "adult", "jav", "18+", "media", "strm",
    }

    _enabled: bool = False
    _notify: bool = True
    _onlyonce: bool = False
    _cron: Optional[str] = None
    _mode: str = "fill"
    _scraper_paths: str = ""
    _exclude_paths: str = ""
    _javdb_host: str = "https://javdb.com"
    _write_nfo: bool = True
    _download_cover: bool = True
    _interval: float = 2.0
    _proxy: bool = False
    _proxy_url: str = ""
    _discover_enabled: bool = True
    _scheduler: Optional[BackgroundScheduler] = None
    _event: Event = Event()

    def init_plugin(self, config: dict = None):
        """读取配置，按需重建一次性或定时任务。"""
        if config:
            self._enabled = bool(config.get("enabled"))
            self._notify = bool(config.get("notify", True))
            self._onlyonce = bool(config.get("onlyonce"))
            self._cron = config.get("cron")
            self._mode = config.get("mode") or "fill"
            self._scraper_paths = config.get("scraper_paths") or ""
            self._exclude_paths = config.get("exclude_paths") or ""
            self._javdb_host = (config.get("javdb_host") or "https://javdb.com").rstrip("/")
            self._write_nfo = bool(config.get("write_nfo", True))
            self._download_cover = bool(config.get("download_cover", True))
            try:
                self._interval = max(0.5, float(config.get("interval") or 2.0))
            except (TypeError, ValueError):
                self._interval = 2.0
            self._proxy = bool(config.get("proxy"))
            self._proxy_url = (config.get("proxy_url") or "").strip()
            self._discover_enabled = bool(config.get("discover_enabled", True))

        # 注册探索页数据源（随插件加载生效，不依赖 enabled）
        if self._discover_enabled:
            eventmanager.register(self.discover_source, ChainEventType.DiscoverSource)
        else:
            eventmanager.remove(self.discover_source, ChainEventType.DiscoverSource)

        self.stop_service()

        if self._onlyonce:
            logger.info("【JavDB刮削】收到「立即运行一次」指令")
            self._scheduler = BackgroundScheduler(timezone=settings.TZ)
            self._scheduler.add_job(
                func=self.__scrape,
                trigger="date",
                run_date=datetime.now(tz=pytz.timezone(settings.TZ)) + timedelta(seconds=3),
                name="JavDB刮削",
            )
            self._onlyonce = False
            self.__save_config()
            if self._scheduler.get_jobs():
                self._scheduler.print_jobs()
                self._scheduler.start()

    @staticmethod
    def _as_list(value) -> List[str]:
        """配置值统一成字符串列表：兼容数组与换行分隔文本。"""
        if isinstance(value, (list, tuple)):
            return [str(v).strip() for v in value if str(v).strip()]
        return [ln.strip() for ln in str(value or "").splitlines() if ln.strip()]

    def _proxies(self):
        """构造 requests 的 proxies 参数：优先手工填写的代理地址。"""
        if self._proxy_url:
            return {"http": self._proxy_url, "https": self._proxy_url}
        if self._proxy:
            host = getattr(settings, "PROXY_HOST", None)
            if host:
                return {"http": host, "https": host}
        return None

    @staticmethod
    def _dir_candidates() -> List[str]:
        """扫描容器内常见媒体根目录（两层），供配置页下拉选择。"""
        out: List[str] = []
        seen = set()
        for root in ("/media", "/downloads", "/data", "/vol1"):
            base = Path(root)
            if not base.exists() or not base.is_dir():
                continue
            try:
                children = sorted([d for d in base.iterdir() if d.is_dir() and not d.name.startswith(".")])
            except (PermissionError, OSError):
                continue
            for d in children:
                sd = str(d)
                if sd not in seen:
                    seen.add(sd)
                    out.append(sd)
                if len(out) > 80:
                    return out
                # 第二层只展开「像媒体库」的父目录，避免把漫画/番剧等海量子目录全列出来
                if d.name.lower() not in JavDBScraper._EXPAND_PARENTS:
                    continue
                try:
                    subs = sorted([x for x in d.iterdir() if x.is_dir() and not x.name.startswith(".")])
                except (PermissionError, OSError):
                    continue
                for sub in subs:
                    ss = str(sub)
                    if ss not in seen:
                        seen.add(ss)
                        out.append(ss)
                    if len(out) > 80:
                        return out
        return out

    def __save_config(self):
        """回写配置（主要用于关闭一次性开关）。"""
        self.update_config({
            "enabled": self._enabled,
            "notify": self._notify,
            "onlyonce": False,
            "cron": self._cron,
            "mode": self._mode,
            "scraper_paths": self._scraper_paths,
            "exclude_paths": self._exclude_paths,
            "javdb_host": self._javdb_host,
            "write_nfo": self._write_nfo,
            "download_cover": self._download_cover,
            "interval": self._interval,
            "proxy": self._proxy,
            "proxy_url": self._proxy_url,
            "discover_enabled": self._discover_enabled,
        })

    def get_state(self) -> bool:
        return self._enabled

    @staticmethod
    def get_command() -> List[Dict[str, Any]]:
        pass

    def get_api(self) -> List[Dict[str, Any]]:
        """探索页数据接口。"""
        return [{
            "path": "/discover",
            "endpoint": self.discover,
            "methods": ["GET"],
            "auth": "bear",
            "summary": "JAVDB 探索",
            "description": "按关键词或番号检索 JavDB，返回 MediaInfo 列表",
            "response_model": schemas.Response[List[schemas.MediaInfo]],
        }]

    def get_service(self) -> List[Dict[str, Any]]:
        """注册定时刮削服务。"""
        if not self._enabled:
            return []
        cron = self._cron or "0 3 * * *"
        try:
            trigger = CronTrigger.from_crontab(cron)
        except Exception as err:
            logger.error(f"【JavDB刮削】cron 表达式无效：{cron}（{err}），改用每天 03:00")
            trigger = CronTrigger.from_crontab("0 3 * * *")
        return [{
            "id": "JavDBScraper",
            "name": "JavDB刮削",
            "trigger": trigger,
            "func": self.__scrape,
            "kwargs": {},
        }]

    # ================= 核心逻辑 =================

    # ================= 探索页数据源 =================

    @staticmethod
    def _discover_filter_ui() -> List[dict]:
        """探索页筛选器：关键词 + 番号。"""
        return [{
            "component": "VTextField",
            "props": {
                "model": "keyword",
                "label": "关键词 / 番号",
                "placeholder": "如 SSIS-001、葵つかさ",
                "clearable": True,
                "density": "compact",
                "hideDetails": True,
            },
        }]

    def discover_source(self, event: MpEvent):
        """向探索页注册 JAVDB 数据源。"""
        if not self._discover_enabled:
            return
        try:
            event_data: DiscoverSourceEventData = event.event_data
            source = schemas.DiscoverMediaSource(
                name="JAVDB",
                media_source="javdb",
                mediaid_prefix="javdb",
                api_path="plugin/JavDBScraper/discover",
                filter_params={"keyword": ""},
                depends={},
                filter_ui=self._discover_filter_ui(),
            )
            if not event_data.extra_sources:
                event_data.extra_sources = [source]
            else:
                event_data.extra_sources.append(source)
            logger.info("【JavDB刮削】已向探索页注册 JAVDB 数据源")
        except Exception as err:
            logger.error(f"【JavDB刮削】注册探索源失败：{err}")

    def _items_to_mediainfo(self, html: str) -> List[schemas.MediaInfo]:
        """把 JavDB 列表页解析成 MediaInfo 列表。"""
        res: List[schemas.MediaInfo] = []
        if not html:
            return res
        items = re.findall(
            r'<a\s+href="(/v/[^"]+)"\s+class="box"\s+title="([^"]*)"(.*?)</a>',
            html, re.S | re.I,
        )
        for href, title, body in items:
            nm = re.search(r"<strong>([^<]+)</strong>", body, re.I)
            number = (nm.group(1) if nm else "").strip()
            cm = re.search(r'<img[^>]+src="([^"]+)"', body, re.I)
            cover = cm.group(1) if cm else ""
            dm = re.search(r'<div class="meta">\s*([0-9]{4}-[0-9]{2}-[0-9]{2})', body, re.I)
            date = dm.group(1) if dm else ""
            sm = re.search(r"([0-9]+\.[0-9]+)分", body)
            score = sm.group(1) if sm else ""
            clean_title = saxutils.unescape(title or "").strip()
            try:
                vote = float(score) if score else None
            except ValueError:
                vote = None
            res.append(schemas.MediaInfo(
                media_source="javdb",
                media_id=number or href.replace("/v/", ""),
                title=clean_title or number,
                original_title=clean_title or number,
                year=date[:4] if date else None,
                release_date=date or None,
                poster_path=cover or None,
                vote_average=vote,
                overview=clean_title or None,
                detail_link=f"{self._javdb_host}{href}",
                type="电影",
                adult=True,
            ))
        return res

    async def discover(self, keyword: str = Query("", description="关键词或番号"),
                       page: int = Query(1, description="页码")):
        """探索页数据接口：按关键词搜索，留空返回首页推荐列表。"""
        host = self._javdb_host or "https://javdb.com"
        if keyword and keyword.strip():
            url = f"{host}/search?q={quote(keyword.strip())}&f=all&page={page}"
        else:
            url = f"{host}/?page={page}"
        try:
            res = RequestUtils(
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                    "Accept-Language": "zh-CN,zh;q=0.9",
                    "Referer": host,
                },
                proxies=self._proxies(),
                timeout=25,
            ).get_res(url)
            if not res or res.status_code != 200 or not res.text:
                logger.warn(f"【JavDB刮削】探索请求失败：{url}")
                return schemas.Response(success=True, data=[])
            data = self._items_to_mediainfo(res.text)
            logger.info(f"【JavDB刮削】探索 keyword={keyword or '(首页)'} page={page} 返回 {len(data)} 条")
            return schemas.Response(success=True, data=data)
        except Exception as err:
            logger.error(f"【JavDB刮削】探索接口异常：{err}")
            return schemas.Response(success=True, data=[])

    def __extract_number(self, name: str) -> Optional[str]:
        """从文件名中提取番号，匹配不到返回 None。

        策略：带分隔符的写法（ABC-123 / ABC_123 / ABC 123）可信度最高，优先匹配；
        无分隔符（ABC123）容易与站点水印（如 hhd800.com@）混淆，作为次选。
        """
        stem = Path(name).stem
        # FC2 优先
        m = self._RE_FC2.search(stem)
        if m:
            return f"FC2-PPV-{m.group(1)}"
        for pattern in (self._RE_SEP_NUM, self._RE_PLAIN_NUM):
            for m in pattern.finditer(stem):
                prefix, digits = m.group(1), m.group(2)
                if prefix.lower() in self._BAD_WORDS:
                    continue
                if len(digits) < 2:
                    continue
                return f"{prefix.upper()}-{digits}"
        return None

    def __parse_search(self, html: str, number: str) -> Optional[Dict[str, Any]]:
        """解析 JavDB 搜索结果，返回与番号匹配的第一条。"""
        if not html:
            return None
        items = re.findall(
            r'<a\s+href="(/v/[^"]+)"\s+class="box"\s+title="([^"]*)"(.*?)</a>',
            html, re.S | re.I,
        )
        target = number.upper().replace("_", "-").replace(" ", "-")
        for href, title, body in items:
            m = re.search(r"<strong>([^<]+)</strong>", body, re.I)
            item_no = (m.group(1) if m else "").upper().strip()
            if not item_no:
                continue
            # 严格匹配番号，避免串号
            if item_no.replace("_", "-").replace(" ", "-") != target:
                continue
            cover = ""
            cm = re.search(r'<img[^>]+src="([^"]+)"', body, re.I)
            if cm:
                cover = cm.group(1)
            date = ""
            dm = re.search(r'<div class="meta">\s*([0-9]{4}-[0-9]{2}-[0-9]{2})', body, re.I)
            if dm:
                date = dm.group(1)
            score = ""
            sm = re.search(r"([0-9]+\.[0-9]+)分", body)
            if sm:
                score = sm.group(1)
            return {
                "number": item_no,
                "title": saxutils.unescape(title or "").strip(),
                "cover": cover,
                "date": date,
                "score": score,
                "detail_url": f"{self._javdb_host}{href}",
            }
        return None

    def __query(self, number: str) -> Optional[Dict[str, Any]]:
        """按番号查询 JavDB。"""
        url = f"{self._javdb_host}/search?q={number}&f=all"
        try:
            res = RequestUtils(
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                    "Accept-Language": "zh-CN,zh;q=0.9",
                    "Referer": self._javdb_host,
                },
                proxies=self._proxies(),
                timeout=20,
            ).get_res(url)
            if not res or not res.text:
                logger.warn(f"【JavDB刮削】{number} 查询无响应")
                return None
            if res.status_code != 200:
                logger.warn(f"【JavDB刮削】{number} 查询返回 {res.status_code}")
                return None
            return self.__parse_search(res.text, number)
        except Exception as err:
            logger.error(f"【JavDB刮削】{number} 查询异常：{err}")
            return None

    def __build_nfo(self, info: Dict[str, Any]) -> str:
        """生成 Jellyfin / Emby 可识别的 movie NFO。"""
        esc = lambda v: saxutils.escape(str(v or ""))
        title = info.get("title") or info.get("number") or ""
        date = info.get("date") or ""
        score = info.get("score") or ""
        lines = [
            '<?xml version="1.0" encoding="utf-8"?>',
            "<movie>",
            f"  <title>{esc(title)}</title>",
            f"  <originaltitle>{esc(title)}</originaltitle>",
            f"  <sorttitle>{esc(info.get('number'))}</sorttitle>",
            f'  <uniqueid type="javdb" default="true">{esc(info.get("number"))}</uniqueid>',
            f"  <num>{esc(info.get('number'))}</num>",
        ]
        if date:
            lines.append(f"  <premiered>{esc(date)}</premiered>")
            lines.append(f"  <releasedate>{esc(date)}</releasedate>")
            lines.append(f"  <year>{esc(date[:4])}</year>")
        if score:
            lines.append(f"  <rating>{esc(score)}</rating>")
        lines.append(f"  <plot>{esc(title)}</plot>")
        lines.append(f"  <website>{esc(info.get('detail_url'))}</website>")
        lines.append(f"  <dateadded>{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</dateadded>")
        lines.append("</movie>")
        return "\n".join(lines) + "\n"

    def __download(self, url: str, dest: Path) -> bool:
        """下载图片到目标路径。"""
        try:
            res = RequestUtils(
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                    "Referer": self._javdb_host,
                },
                proxies=self._proxies(),
                timeout=30,
            ).get_res(url)
            if not res or res.status_code != 200 or not res.content:
                return False
            if len(res.content) < 2048:
                return False
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(res.content)
            return True
        except Exception as err:
            logger.error(f"【JavDB刮削】下载封面失败 {url}：{err}")
            return False

    def __write(self, video: Path, info: Dict[str, Any]) -> Tuple[List[str], List[str]]:
        """按模式写入元数据与封面，返回（已做, 跳过）。"""
        done, skip = [], []
        nfo_path = video.with_suffix(".nfo")
        poster_path = video.parent / f"{video.stem}-poster.jpg"

        # 元数据
        if self._write_nfo:
            if self._mode == "cover":
                skip.append("nfo(仅更新封面模式)")
            elif self._mode == "fill" and nfo_path.exists():
                skip.append("nfo(已存在)")
            else:
                nfo_path.write_text(self.__build_nfo(info), encoding="utf-8")
                done.append("nfo")

        # 封面
        if self._download_cover and info.get("cover"):
            if self._mode == "fill" and poster_path.exists() and poster_path.stat().st_size > 2048:
                skip.append("封面(已存在)")
            elif self.__download(info["cover"], poster_path):
                done.append("封面")
            else:
                skip.append("封面(下载失败)")
        return done, skip

    def __scrape(self):
        """执行一轮刮削。"""
        if self._event.is_set():
            self._event.clear()

        dirs = [Path(p) for p in self._as_list(self._scraper_paths)]
        if not dirs:
            logger.warn("【JavDB刮削】未配置刮削目录，任务结束")
            return

        excludes = self._as_list(self._exclude_paths)

        logger.info(f"【JavDB刮削】开始，目录 {len(dirs)} 个，模式={self._mode}，站点={self._javdb_host}")
        stat = {"total": 0, "hit": 0, "miss": 0, "done": 0, "skip": 0, "err": 0, "nfo": 0, "cover": 0}
        details: List[str] = []

        for base in dirs:
            if not base.exists():
                logger.warn(f"【JavDB刮削】目录不存在，跳过：{base}")
                continue
            for video in base.rglob("*"):
                if self._event.is_set():
                    logger.info("【JavDB刮削】收到停止信号，中断本轮")
                    break
                if not video.is_file() or video.suffix.lower() not in self._VIDEO_EXT:
                    continue
                if self._is_excluded(video, excludes):
                    continue
                stat["total"] += 1
                number = self.__extract_number(video.name)
                if not number:
                    stat["miss"] += 1
                    continue
                stat["hit"] += 1
                info = self.__query(number)
                if not info:
                    stat["miss"] += 1
                    continue
                try:
                    done, skip = self.__write(video, info)
                    if done:
                        stat["done"] += 1
                        stat["nfo"] += 1 if "nfo" in done else 0
                        stat["cover"] += 1 if "封面" in done else 0
                        if len(details) < 15:
                            details.append(f"{video.name} → {number}（{'/'.join(done)}）")
                    if skip:
                        stat["skip"] += 1
                except Exception as err:
                    stat["err"] += 1
                    logger.error(f"【JavDB刮削】写入失败 {video}：{err}")
                time.sleep(self._interval)

        summary = (
            f"扫描 {stat['total']} 个视频｜识别番号 {stat['hit']}｜写入 {stat['done']}"
            f"（nfo {stat['nfo']} / 封面 {stat['cover']}）｜跳过 {stat['skip']}｜"
            f"未匹配 {stat['miss']}｜异常 {stat['err']}"
        )
        logger.info(f"【JavDB刮削】完成：{summary}")
        if self._notify:
            text = summary
            if details:
                text += "\n\n" + "\n".join(f"· {d}" for d in details)
            self.post_message(
                mtype=NotificationType.Plugin,
                title="【JavDB刮削】任务完成",
                text=text,
            )

    def _is_excluded(self, video: Path, excludes: List[str]) -> bool:
        """判断文件是否落在排除目录内。"""
        if not excludes:
            return False
        vpath = str(video)
        return any(ex and ex in vpath for ex in excludes)

    def stop_service(self):
        """停止调度器。"""
        try:
            if self._scheduler:
                self._scheduler.remove_all_jobs()
                if self._scheduler.running:
                    self._scheduler.shutdown()
                self._scheduler = None
        except Exception as err:
            logger.error(f"【JavDB刮削】停止调度器异常：{err}")

    def get_form(self) -> Tuple[List[dict], Dict[str, Any]]:
        """配置表单。"""
        # 目录候选：每次渲染时扫描容器内实际存在的目录，供下拉选择
        dir_items = self._dir_candidates()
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
                                    "props": {
                                        "model": "enabled", "label": "启用插件",
                                        "hint": "开启后按下方定时规则自动刮削",
                                        "persistent-hint": True,
                                    },
                                }],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 3},
                                "content": [{
                                    "component": "VSwitch",
                                    "props": {"model": "notify", "label": "发送通知",
                                              "hint": "任务完成后推送结果", "persistent-hint": True},
                                }],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 3},
                                "content": [{
                                    "component": "VSwitch",
                                    "props": {"model": "onlyonce", "label": "立即运行一次",
                                              "hint": "保存后约 3 秒开始执行一轮", "persistent-hint": True},
                                }],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 3},
                                "content": [{
                                    "component": "VSwitch",
                                    "props": {"model": "proxy", "label": "使用代理",
                                              "hint": "JavDB 直连不通时开启", "persistent-hint": True},
                                }],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 3},
                                "content": [{
                                    "component": "VSwitch",
                                    "props": {"model": "discover_enabled", "label": "探索页数据源",
                                              "hint": "在首页「探索」增加 JAVDB 标签页", "persistent-hint": True},
                                }],
                            },
                        ],
                    },
                    {
                        "component": "VRow",
                        "content": [
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 8},
                                "content": [{
                                    "component": "VTextField",
                                    "props": {
                                        "model": "proxy_url",
                                        "label": "代理地址（手工填写）",
                                        "placeholder": "http://192.168.31.18:7890",
                                        "clearable": True,
                                        "density": "compact",
                                        "hint": "填了就优先用这个地址；留空时按「使用代理」开关走系统代理",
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
                                "props": {"cols": 12, "md": 4},
                                "content": [{
                                    "component": "VSelect",
                                    "props": {
                                        "model": "mode", "label": "写入模式",
                                        "items": [
                                            {"title": "完全覆盖（覆盖现有图片与元数据）", "value": "overwrite"},
                                            {"title": "仅更新封面（只换图片，不动元数据）", "value": "cover"},
                                            {"title": "补充模式（只补缺失，不改已有）", "value": "fill"},
                                        ],
                                        "hint": "建议先用「补充模式」试跑", "persistent-hint": True,
                                    },
                                }],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 4},
                                "content": [{
                                    "component": "VTextField",
                                    "props": {
                                        "model": "cron", "label": "定时表达式（Cron）",
                                        "placeholder": "0 3 * * *",
                                        "hint": "默认每天 03:00", "persistent-hint": True,
                                    },
                                }],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 4},
                                "content": [{
                                    "component": "VTextField",
                                    "props": {
                                        "model": "javdb_host", "label": "JavDB 地址",
                                        "placeholder": "https://javdb.com",
                                        "hint": "镜像站可换", "persistent-hint": True,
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
                                "props": {"cols": 12, "md": 6},
                                "content": [{
                                    "component": "VCombobox",
                                    "props": {
                                        "model": "scraper_paths", "label": "刮削目录",
                                        "items": [{"title": d, "value": d} for d in dir_items],
                                        "multiple": True, "chips": True, "closableChips": True,
                                        "clearable": True, "density": "compact",
                                        "hint": "下拉选择系统已有目录，也可直接输入容器内路径后回车",
                                        "persistent-hint": True,
                                    },
                                }],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 6},
                                "content": [{
                                    "component": "VCombobox",
                                    "props": {
                                        "model": "exclude_paths", "label": "排除目录",
                                        "items": [{"title": d, "value": d} for d in dir_items],
                                        "multiple": True, "chips": True, "closableChips": True,
                                        "clearable": True, "density": "compact",
                                        "hint": "下拉选择或手填，命中任意一项即跳过",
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
                                    "component": "VSwitch",
                                    "props": {"model": "write_nfo", "label": "写入 NFO", "persistent-hint": True,
                                              "hint": "生成 Jellyfin/Emby 识别的 .nfo"},
                                }],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 3},
                                "content": [{
                                    "component": "VSwitch",
                                    "props": {"model": "download_cover", "label": "下载封面",
                                              "hint": "保存为 <文件名>-poster.jpg", "persistent-hint": True},
                                }],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 3},
                                "content": [{
                                    "component": "VTextField",
                                    "props": {"model": "interval", "label": "请求间隔（秒）",
                                              "type": "number", "placeholder": "2",
                                              "hint": "过小易触发反爬", "persistent-hint": True},
                                }],
                            },
                        ],
                    },
                    {
                        "component": "VRow",
                        "content": [{
                            "component": "VCol",
                            "props": {"cols": 12},
                            "content": [{
                                "component": "VAlert",
                                "props": {
                                    "type": "info", "variant": "tonal", "border": "start",
                                    "density": "compact",
                                },
                                "content": [{
                                    "component": "div",
                                    "text": "说明：按文件名中的番号查询 JavDB 获取封面与标题/日期/评分；"
                                            "番号识别失败的文件会跳过。请遵守目标站点的访问规则，"
                                            "请求间隔建议 ≥ 2 秒。",
                                }],
                            }],
                        }],
                    },
                ],
            }
        ], {
            "enabled": False,
            "notify": True,
            "onlyonce": False,
            "mode": "fill",
            "cron": "0 3 * * *",
            "javdb_host": "https://javdb.com",
            "scraper_paths": [],
            "exclude_paths": [],
            "write_nfo": True,
            "download_cover": True,
            "interval": 2,
            "proxy": False,
            "proxy_url": "",
            "discover_enabled": True,
        }

    def get_page(self) -> List[dict]:
        pass
