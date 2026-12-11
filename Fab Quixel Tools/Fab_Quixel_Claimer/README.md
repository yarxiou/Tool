# Fab Quixel Claimer

借用户自己的浏览器登录态，把 Fab 上免费开放的 Quixel Megascans 素材逐个加入自己的 Epic / Fab 库。

## 功能

- 三种登录态读取方式：CDP 读取已打开的 Edge 窗口、解密专用 profile Cookie、手动粘贴 Cookie。
- 登录检测间隔可调（1–60 秒），避免自动化风控误判。
- 逐个调用 `add-to-library`；状态文件持久化，中断后重跑自动跳过已入库素材。
- **清单快照 + 断点续跑**：首次运行自动枚举建立待入库清单（`claim_queue.json`），之后重启直接读清单、按 UID 断点从上次位置继续，不再重复全量枚举翻页。新素材上架后点「重建清单」更新。
- 失败素材单独记入清单并在本轮继续推进，不会卡住整轮；结束时汇总失败明细。
- 暂停 / 继续（含超时中断后的续跑）、停止；进度栏独立于日志展示阶段、断点位置 / 队列总数 / 快照时间与计数。
- 逐条成功日志：标题、类型、分类、UID、本次运行第几个、本机累计第几个、入库时间。
- 两阶段枚举绕过 Fab 单查询约 5000 条上限：先按类型逐页领取，再按分类补查漏项。
- 网络超时自动重试 3 次；10 秒心跳日志，便于判断是否仍在运行。

## 文件

| 文件 | 说明 |
|---|---|
| `fab_cdp_claim.py` | 核心逻辑 + CLI 入口 |
| `fab_quixel_claim.py` | 简化 CLI 入口 |
| `fab_quixel_claim_gui.py` | PySide6 GUI |
| `fab_megascans_downloader.py` | 共享枚举模块副本（来自 `fab-megascans-downloader/`），供入库器查找素材；两份内容一致，修改需同步 |
| `Fab_Quixel_Claimer.spec` | GUI EXE 打包配置 |
| `Fab_Quixel_Claimer_CLI.spec` | CLI EXE 打包配置 |

## 安装

- Windows 10/11 + Microsoft Edge（使用 DPAPI 与 Edge profile 路径）。
- Python 3.10+。

```bash
pip install -r requirements.txt
```

## GUI 用法

```bash
python fab_quixel_claim_gui.py
```

1. 点「1. 打开登录窗口」——启动普通 Edge 窗口，程序退出不会关闭它。
2. 在该窗口登录 Epic / Fab，登录后关闭浏览器窗口。
3. 点「2. 读取登录态」。若自动检测不到，改用「从配置读取」或「粘贴 Cookie」。
4. 设置检测间隔、素材类型、数量上限、入库间隔。
5. 点「3. 一键入库」，确认后开始。运行中可暂停 / 继续 / 停止。
6. 首次入库会自动建立清单（较慢）；之后重启直接从断点续跑。新素材上架后点「重建清单」更新清单。

## CLI 用法

```bash
python fab_cdp_claim.py open                # 打开登录窗口
python fab_cdp_claim.py read                # 从浏览器读取登录态
python fab_cdp_claim.py profile             # 从专用 profile 读取登录态
python fab_cdp_claim.py check               # 检查当前登录态
python fab_cdp_claim.py claim 10 1.5        # 入库，最多 10 个，间隔 1.5 秒
python fab_cdp_claim.py rebuild             # 重建待入库清单（全量枚举）
python fab_cdp_claim.py queue               # 查看清单断点 / 失败项
python fab_cdp_claim.py claim-reset         # 清空入库状态与清单（下次重建）
```

## 状态文件与隐私

| 用途 | 位置 |
|---|---|
| 登录态 | `%LOCALAPPDATA%/FabQuixelClaimer/cookies.json` |
| 入库状态 | `%LOCALAPPDATA%/FabQuixelClaimer/claim_state.json` |
| 清单快照与断点 | `%LOCALAPPDATA%/FabQuixelClaimer/claim_queue.json` |
| 临时浏览器 profile | `%LOCALAPPDATA%/FabQuixelClaimer/edge-profile` |

**这些文件含 Cookie / 账号信息，勿提交或分享。** 清单快照与账号绑定，换账号会自动重建；清空入库状态会同时清空清单。

## 打包 EXE

在本目录执行：

```bash
pyinstaller --clean -y Fab_Quixel_Claimer.spec
pyinstaller --clean -y Fab_Quixel_Claimer_CLI.spec
```

spec 已保留 `--hidden-import`（`fab_cdp_claim`、`fab_megascans_downloader`、`websocket`、`cryptography`），缺失会导致运行时导入失败。

## 常见问题

- **检测不到登录态**：先关闭登录用的 Edge 窗口，再点「从配置读取」；仍失败则点「粘贴 Cookie」。
- **重启后又从第 1 个开始**：正常不会。清单快照会记录断点，重启直接续跑；若被重建/清空则从头（已入库素材自动跳过，只费本地判断不费网络）。
- **入库到约 1.3 万个就停**：Fab 单查询约 5000 条上限；当前版本按分类补查，重跑一次即可领取漏项。
- **入库间隔太小**：建议 1–2 秒。过快容易触发超时或风控。
- **日志长时间不动**：每 10 秒有心跳和阶段输出；心跳也停止说明进程被挂起或网络不可用。
