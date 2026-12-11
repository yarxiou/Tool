# Fab Megascans Downloader

免登录批量下载 Fab 上免费开放的 Quixel Megascans 素材。

## 功能

- 4 类素材（`3d-model` / `material` / `decal` / `brush`），支持画质、格式、类型筛选。
- 断点续传（`.part` + HTTP Range）、失败重试、并发下载、请求限速、磁盘空间保护。
- 下载链接约 5 分钟过期（`HTTP 410`），自动重新申请链接，不会因此中断。
- 状态文件 + 目录扫描 + 文件大小校验，重复运行只下载缺少的素材。
- CLI 与 GUI 两种入口；GUI 需确认后才真正下载，支持预览清单与停止。

## 文件

| 文件 | 说明 |
|---|---|
| `fab_megascans_downloader.py` | 核心逻辑 + CLI 入口 |
| `fab_megascans_gui.py` | PySide6 GUI |
| `Fab_Megascans_Downloader.spec` | CLI EXE 打包配置 |
| `Fab_Megascans_GUI.spec` | GUI EXE 打包配置 |

## 安装

CLI 仅用 Python 标准库（Python 3.10+）。GUI 需额外安装 PySide6：

```bash
pip install -r requirements.txt
```

## CLI 用法

```bash
# 预览，不下载
python fab_megascans_downloader.py --limit 10 --dry-run

# 下载全部（交互确认）
python fab_megascans_downloader.py

# 指定类型 / 画质 / 并发，跳过确认
python fab_megascans_downloader.py --types material decal --quality 2k --workers 4 --yes

# 指定输出目录与强制格式
python fab_megascans_downloader.py --folder D:/Assets/Megascans --format fbx
```

主要参数：`--folder` `--types` `--limit` `--quality` `--format` `--workers` `--delay` `--retries` `--min-free-gb` `--dry-run` `--yes`。

## GUI 用法

```bash
python fab_megascans_gui.py
```

设置输出目录、类型、画质、格式、数量、并发、间隔、重试、磁盘阈值后，点「读取清单并确认下载」，在确认弹窗中同意后才开始。另有「仅预览清单」「停止」「重新检测目录」。

## 输出与状态

- 默认输出：`~/Downloads/Quixel_Megascans`，按素材类型和分类建子目录。
- 状态文件：`<输出目录>/.download_state.json`。删除它并点「重新检测目录」可强制重新扫描。

## 打包 EXE

在本目录执行：

```bash
pyinstaller --clean -y Fab_Megascans_Downloader.spec
pyinstaller --clean -y Fab_Megascans_GUI.spec
```

产物在 `dist/`。

## 常见问题

- **`HTTP 410 Gone`**：签名链接过期，程序自动换链重试。
- **重复下载**：正常不会；若目录被移动，点「重新检测目录」重建索引。
- **磁盘不足**：默认剩余空间低于 20 GB 停止，可用 `--min-free-gb` 或 GUI 调整。
