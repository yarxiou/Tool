"""本地配置持久化。"""
import json
import sys
from pathlib import Path

CONFIG_DIR = Path.home() / ".e621_tag_downloader"
CONFIG_FILE = CONFIG_DIR / "config.json"


def _default_download_dir() -> str:
    if getattr(sys, "frozen", False):
        return str(Path(sys.executable).parent / "downloads")
    return str(Path.cwd() / "downloads")


DEFAULTS = {
    "user_agent": "E621TagDownloader/1.0 (by local_user)",
    "download_dir": _default_download_dir(),
    "request_delay": 1.0,      # API 请求间隔（秒）
    "download_delay": 0.3,     # 单次文件下载间隔（秒）
    "max_concurrent": 3,       # 最大并发下载数
    "max_tags": 20000,         # 最多抓取标签数
    "tag_page_size": 320,      # 标签分页大小（e621 上限 320）
    "post_page_size": 320,     # 帖子分页大小（e621 上限 320）
    "rating": "any",           # any / safe / questionable / explicit
    "naming_template": "{tags}_{index}.{ext}",  # 批量命名模板
    "retry_count": 4,          # 网络失败重试次数
    "retry_backoff": 1.0,      # 重试退避基数（秒）
    "proxy": "",               # 空=系统代理；none=禁用；否则 http://host:port
    "tag_refresh_interval": 2.0,  # 抓取标签时每批刷新间隔（秒）
    "batch_download_limit": 0,    # 批量下载上限，0=不限；部分下载不受限
    "quick_search": True,         # 手动输入时联想已抓取标签
    "quick_search_limit": 10,     # 联想结果条数
    "layout_main_weights": [0.57, 0.43],        # 左网页 / 右功能 比例
    "layout_right_weights": [0.52, 0.33, 0.15],  # 右侧 标签 / 功能 / 日志 比例
}


def load() -> dict:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    cfg = dict(DEFAULTS)
    if CONFIG_FILE.exists():
        try:
            cfg.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
        except Exception:
            pass
    return cfg


def save(cfg: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(
        json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8"
    )
