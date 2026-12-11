"""构建 Windows EXE（onedir，内含 QtWebEngine 资源）。"""
import sys
from pathlib import Path

import PyInstaller.__main__

ROOT = Path(__file__).resolve().parent
ARGS = [
    str(ROOT / "main.py"),
    "--noconfirm",
    "--windowed",
    "--onedir",
    "--name", "E621TagDownloader",
    "--distpath", str(ROOT / "dist"),
    "--workpath", str(ROOT / "build"),
    "--specpath", str(ROOT),
    "--collect-all", "PySide6",
    "--hidden-import", "PySide6.QtWebEngineCore",
    "--hidden-import", "PySide6.QtWebEngineWidgets",
    "--hidden-import", "PySide6.QtWebChannel",
    "--hidden-import", "requests",
]

if __name__ == "__main__":
    if "--incremental" not in sys.argv:
        ARGS.append("--clean")
    print("Building EXE...")
    PyInstaller.__main__.run(ARGS)
    exe = ROOT / "dist" / "E621TagDownloader" / "E621TagDownloader.exe"
    print(f"Done: {exe}")
    sys.exit(0 if exe.exists() else 1)
