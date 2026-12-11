"""下载记录：帖子 ID -> 链接与本地路径。"""
import json
from pathlib import Path

import config

HISTORY_FILE = config.CONFIG_DIR / "download_history.json"


def load() -> dict:
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save(data: dict) -> None:
    config.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    HISTORY_FILE.write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def file_exists(entry: dict | None) -> bool:
    if not entry:
        return False
    path = entry.get("path")
    return bool(path and Path(path).exists())
