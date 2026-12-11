# Tool

本仓库收录多个桌面小工具：

- [Fab Quixel Tools](#fab-quixel-tools) —— Fab 免费 Quixel Megascans 批量下载与一键入库
- [E621TagDownloader](#e621tagdownloader) —— e621 标签浏览与批量下载

---

# E621TagDownloader

一个带内嵌浏览器的 e621 标签浏览与批量下载桌面程序。程序使用 Python + PySide6 编写，可抓取/输入标签、预览筛选结果、批量下载，并支持部分选择下载、下载历史记录、重复文件确认和自定义文件命名。

> 本工具仅供个人合法合规使用。使用前请确认你有权访问和下载相关内容，并遵守 e621 网站规则以及所在地法律法规。

## 主要功能

- **内嵌浏览器**：程序启动后自动打开 e621 主页，也可以在预览中查看标签筛选结果。
- **标签抓取**：分页抓取网站现有标签，按可设置间隔增量刷新，不必等全部抓完才显示。
- **标签排序与搜索**：支持按数量/名称排序、正序/逆序切换、关键词搜索。
- **手动输入标签**：无需抓取即可直接输入任意标签，支持空格、逗号、中文逗号分隔。
- **快速搜索联想**：手动输入时，根据已抓取标签自动补全候选词。
- **标签芯片区**：抓取到的标签以虚拟化的芯片块展示，只绘制可视区域，适合上万标签。
- **预览**：在内置浏览器中查看当前标签组合对应的网页内容。
- **下载全部**：枚举当前筛选结果并批量下载，可设置批量下载数量上限。
- **部分下载**：点击封面不跳转页面，只高亮并记录链接；确认后再下载所选内容。
- **批量命名**：使用模板为下载文件自动命名，默认 `{tags}_{index}.{ext}`。
- **下载记录**：记录每个帖子链接和本地保存路径。
- **重复文件确认**：再次下载时检查记录与文件是否仍存在，重复项通过非模态窗口批量或逐项确认，不阻塞其他下载。
- **限速与并发**：可设置 API 请求间隔、文件下载间隔、最大并发数、失败重试和代理。
- **可调布局**：左侧网页、右侧功能区；左右比例与右侧各区域高度可拖动调整并保存。
- **深色界面**：主要界面、滚动条和占位页统一为深色主题。

## 快速开始

### 方式一：使用已打包 EXE

1. 下载并解压完整目录，确保有以下结构：
   ```text
   E621TagDownloader/
   ├─ E621TagDownloader.exe
   └─ _internal/
   ```
2. 运行 `E621TagDownloader.exe`。
3. 程序启动后会打开 e621 主页。
4. 在右侧手动输入标签，或点击「抓取全部标签」。
5. 点击标签加入已选区域。
6. 选择操作：
   - **预览**：查看当前标签筛选结果；
   - **下载全部**：下载当前筛选结果；
   - **部分下载**：点选封面后，再点「确认下载所选封面」。

> 分发 EXE 时必须连同 `_internal` 文件夹一起压缩。`_internal` 包含 Python 运行时、PySide6/Qt、QtWebEngine/Chromium 组件和项目依赖；单独复制 EXE 无法运行。

### 方式二：从源码运行

需要 Windows 10/11 x64，建议 Python 3.13。

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

## 使用流程

1. **设置网络与下载参数（可选）**  
   点击「设置」，可配置 User-Agent、代理、请求间隔、下载间隔、并发数、重试次数、评分过滤、下载目录、命名模板等。
2. **获取标签**
   - 点击「抓取全部标签」从网站抓取；抓到的标签会分批刷新。
   - 或直接在「手动输入标签」输入框中输入标签并添加。
3. **选择标签**  
   点击抓取区标签芯片即可加入已选区；鼠标悬停在已选芯片上可点右上角 `×` 移除。
4. **预览或下载**
   - 「预览」：左侧浏览器显示标签筛选页面。
   - 「下载全部」：下载筛选结果，批量下载受「批量下载数量上限」约束。
   - 「部分下载」：进入选择模式后，点击封面只记录不跳转；确认后下载所选项目。部分下载不受批量上限约束。
5. **处理重复下载**  
   若同一链接此前下载过且文件仍存在，会加入重复确认窗口。可以选择全部同意、全部拒绝或逐项处理，其他下载任务不会被阻塞。

## 常用设置说明

| 设置项         | 说明                                              |
| ----------- | ----------------------------------------------- |
| User-Agent  | 请求网站时使用的标识，遇到 403 时可改为带联系方式的标识                  |
| 下载目录        | 下载文件保存位置；源码运行时默认当前目录 `downloads`                |
| API 请求间隔    | 每次标签/帖子请求之间的等待秒数                                |
| 文件下载间隔      | 每个文件下载之间的等待秒数                                   |
| 最大并发数       | 同时下载的文件数量                                       |
| 重试次数 / 退避基数 | 网络失败时的重试策略                                      |
| 代理          | 留空使用系统代理；`none` 禁用代理；也可填 `http://host:port`     |
| 标签刷新间隔      | 抓取标签时每批数据显示到界面的间隔秒数                             |
| 评分过滤        | `any` / `safe` / `questionable` / `explicit`    |
| 批量下载数量上限    | `0` 表示不限；只约束「下载全部」                              |
| 快速搜索联想      | 手动输入时按已抓取标签自动补全                                 |
| 联想结果条数      | 自动补全候选数量                                        |
| 文件命名模板      | 支持 `{tags}`、`{index}`、`{id}`、`{ext}`、`{rating}` |

文件命名模板示例：

```text
{tags}_{index}.{ext}          -> anthro_hi_res_1.png
{id}_{index:03d}.{ext}        -> 123456_001.jpg
{tags}-{rating}-{index}.{ext} -> anthro-safe-1.png
```

## 打包 EXE

项目使用 PyInstaller 的 `onedir` 模式打包：

```bash
python build_exe.py
```

增量构建：

```bash
python build_exe.py --incremental
```

构建结果：

```text
dist/E621TagDownloader/
├─ E621TagDownloader.exe
└─ _internal/
```

由于包含 QtWebEngine/Chromium，打包目录通常较大，约数百 MB。

## 项目结构

```text
E621TagDownloader/
├─ main.py                  # 程序入口
├─ main_window.py           # 主窗口、任务线程与业务流程
├─ config.py                # 默认配置与配置读写
├─ requirements.txt         # Python 依赖
├─ build_exe.py             # PyInstaller 打包脚本
├─ core/
│  ├─ api.py                # e621 API 客户端、限速与重试
│  ├─ downloader.py         # 并发下载、命名与历史记录写入
│  ├─ history.py            # 下载记录持久化
│  ├─ models.py             # Tag / Post 数据模型
│  └─ __init__.py
└─ widgets/
   ├─ browser.py            # 内嵌浏览器与部分下载点击拦截
   ├─ duplicate_dialog.py   # 重复下载确认窗口
   ├─ settings.py           # 设置窗口
   ├─ tag_widgets.py        # 标签虚拟视图、芯片、搜索联想
   └─ __init__.py
```

## 配置与数据位置

程序运行时的数据默认保存在用户主目录，而不是源码目录：

```text
~/.e621_tag_downloader/config.json
~/.e621_tag_downloader/download_history.json
```

下载目录默认：

- EXE 运行：EXE 同级的 `downloads`
- 源码运行：当前工作目录下的 `downloads`

可在设置中修改下载目录。

## 常见问题

**1. 只复制 EXE 后打不开？**  
需要连同 `_internal` 文件夹一起复制，保持目录结构不变。

**2. 抓取标签报 410？**  
e621 标签接口分页上限当前为 320，程序默认已按该上限处理。旧版本默认 1000 会触发 410。

**3. 抓取标签报代理错误？**  
可在设置中尝试将代理设为 `none`，或增大重试次数/退避基数。

**4. 标签太多会卡吗？**  
标签区使用虚拟绘制，只创建可视区域的渲染内容。滚动条高度由真实行数决定，适合大量标签。

**5. 部分下载点击封面仍然跳转？**  
请确认先点击「部分下载」再点击封面。普通预览模式下点击链接会正常跳转。

## 待完善

- 增加更完整的错误日志导出。
- 增加下载队列暂停/恢复。
- 增加多平台支持。
- 增加更细粒度的站点 API 兼容检测。

---

# Fab Quixel Tools

Fab 免费 Quixel Megascans 素材的**批量下载器**与**一键入库器**。

> 免责声明：本工具仅调用 Fab 站点自身使用的公开 HTTP 接口，用于管理你有权免费获取的素材。请遵守 Fab / Epic 服务条款及所在地法律，不得用于绕过付费或其他滥用行为。

## 功能

| | 下载器 | 一键入库器 |
|---|---|---|
| 入口 | `fab_megascans_downloader.py` / `fab_megascans_gui.py` | `fab_cdp_claim.py` / `fab_quixel_claim_gui.py` |
| 登录 | 不需要 | 用户本人 Edge 登录态 |
| 输出 | `~/Downloads/Quixel_Megascans` | 当前 Epic 账户库 |

- **下载器**：4 类素材筛选；断点续传；签名链接过期（`HTTP 410`）自动换链；并发与限速；状态文件 + 目录扫描去重；GUI 确认后执行。
- **入库器**：CDP / 专用 profile Cookie 解密 / 手动粘贴三种登录态读取；可调登录检测间隔；清单快照 + UID 断点续跑（重启不从第 1 个开始，失败项记录后继续）；暂停 / 继续 / 停止；逐条成功日志（标题、类型、分类、UID、本次第几个、本机累计第几个、时间）；两阶段枚举绕过单查询约 5000 条上限；超时重试 3 次与 10 秒心跳日志。

源码按项目分目录，每个目录独立包含源码、README、requirements 与 PyInstaller 配置：

| 目录 | 说明 |
|---|---|
| [`Fab_Megascans_Downloader/`](Fab_Megascans_Downloader/) | 下载器 CLI / GUI（含早期打包的 EXE） |
| [`Fab_Quixel_Claimer/`](Fab_Quixel_Claimer/) | 入库器核心 / 兼容 CLI / GUI |

入库器目录内附 `fab_megascans_downloader.py` 副本，用于枚举素材；两份内容一致。

## 安装与运行

Python 3.10+（验证版本 3.13）。下载器 CLI 零第三方依赖；GUI 与入库器需要 PySide6 / cryptography / websocket-client。入库器目前面向 Windows + Edge。

```bash
cd Fab_Megascans_Downloader
pip install -r requirements.txt
python fab_megascans_gui.py      # 下载器 GUI

cd ../Fab_Quixel_Claimer
pip install -r requirements.txt
python fab_quixel_claim_gui.py   # 入库器 GUI
```

CLI 示例：

```bash
cd Fab_Megascans_Downloader
python fab_megascans_downloader.py --limit 10 --dry-run

cd ../Fab_Quixel_Claimer
python fab_cdp_claim.py open       # 打开登录窗口
python fab_cdp_claim.py read       # 从浏览器读取登录态
python fab_cdp_claim.py check      # 检查登录态
python fab_cdp_claim.py claim 10 1.5   # 入库 10 个，间隔 1.5 秒
```

入库器 GUI 流程：打开登录窗口 → 在 Edge 中登录 Epic/Fab → 关闭浏览器 → 读取登录态（失败时用「从配置读取」或「粘贴 Cookie」）→ 确认入库。

## 本地状态文件

- 下载状态：`<输出目录>/.download_state.json`
- 登录态与入库状态：`%LOCALAPPDATA%/FabQuixelClaimer/`

这些文件含 Cookie / 账号信息，**勿提交或分享**。`.gitignore` 已排除 `*.json`。

## 打包 EXE

```bash
cd Fab_Megascans_Downloader
pyinstaller --clean -y Fab_Megascans_GUI.spec

cd ../Fab_Quixel_Claimer
pyinstaller --clean -y Fab_Quixel_Claimer.spec
```

入库器打包必须保留 spec 中的 `hiddenimports`，否则运行时缺少 `fab_megascans_downloader` / `websocket` / `cryptography`。

## 常见问题

- **`HTTP 410 Gone`**：下载签名链接过期，程序自动重新申请。
- **入库到约 1.3 万个就停**：Fab 单查询约 5000 条上限；当前版本按分类补查，重跑即可领取漏项。
- **检测不到登录态**：关闭登录用 Edge 窗口后点「从配置读取」；仍失败则粘贴 Cookie。
- **入库间隔建议 1–2 秒**：过快容易超时或触发风控。
- **日志长时间不动**：程序每 10 秒输出心跳与当前阶段；若心跳也停止，检查进程与网络。
