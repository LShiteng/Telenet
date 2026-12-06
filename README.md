# Telenet · 多平台智能会议自动录屏终端 (WeMeetAutoRecorder)

![Version](https://img.shields.io/badge/version-v1.0.0-06b6d4?style=flat-square)
![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-2563eb?style=flat-square)
![Python](https://img.shields.io/badge/python-3.11%2B-3b82f6?style=flat-square)
![UI](https://img.shields.io/badge/UI-PySide6%20Cyber--Tech-6366f1?style=flat-square)

一款面向 Windows 10/11 的**开箱即用、多平台智能会议自动录屏桌面终端**，支持 **腾讯会议**、**Zoom（桌面端）** 与 **Google Meet（网页端）**。采用暗夜赛博科技风动态界面，底层基于 **OBS Studio 隔离引擎 + FFmpeg 无损转封装**，实现无人值守自动入会、手动入会后台自动监听、投屏实时预览、散会自动结束录屏，以及不打扰日常办公的无感后台录制。

---

## 支持平台与能力矩阵

| 平台 | 自动入会方式 | 登录态管理 | 音频隔离与防遮挡 | 散会自动停录 |
| :--- | :--- | :--- | :--- | :--- |
| **腾讯会议** | `wemeet://` 协议 + UIA 辅助（适配 3.43 `nxui`） | **直接弹出扫码登录弹窗**，登录一次持久化复用 | WGC 窗口捕获 + 仅录 `wemeetapp.exe` + 自动点掉“正在录制”弹框 | 识别散会弹窗 / 窗口关闭 / 返回大厅自动停录 |
| **Zoom** | 粘贴 `zoom.us/j/...` 自动提取会议号与密码，`zoommtg://` 一键入会 | 复用本机 Zoom 客户端登录态 | WGC 锁定 `ZPContentViewWndClass` + 仅录 `Zoom.exe` + 自动点掉 `Got it` | 会议室窗口关闭后自动停录转 MP4 |
| **Google Meet** | 粘贴 `meet.google.com/xxx-xxxx-xxx` 自动识别并打开 | **默认复用本机 Chrome / Edge 已有谷歌账号**（零二次登录），可选独立隔离模式 | 独立无标签栏应用窗（`--app`）捕获，支持自动静音与加入辅助 | 识别离会页面 / 窗口关闭自动停录 |

---

## 核心特性

### 1. 智能邀请一键解析 + 全模式散会自动停录
- **整段会议邀请智能解析**：复制微信 / 飞书 / 邮件中的任意多行会议邀请，直接粘贴或点「一键读取剪贴板」，自动提取平台、会议主题、会议号、密码、开始时间与时长；定时任务支持随时编辑与侧边栏下场倒计时。
- **四种录屏触发 + 散会自动停录**：定时自动入会（单次/每周）、一键立即入会、手动入会后台自动监听（三平台多选）、顶部手动开录，散会全部自动停止并秒级转封装 `.mp4`。

### 2. 真实音频电平 + 置顶悬浮胶囊 + 重点书签笔记
- **OBS 真实音量跳动**：录屏中实时订阅 OBS `InputVolumeMeters`，顶部与悬浮胶囊实时跳动，彻底告别“盲录无声”焦虑。
- **置顶迷你悬浮胶囊**：录屏时自动在屏幕右上角显示半透明迷你胶囊（计时器 + 实时 VU 电平 + 一键标重点 + 停录），双击胶囊唤回主窗。
- **实时重点书签 & 自动导出 Markdown 笔记**：会中点击 `🔖 重点` 或按 `Ctrl+Alt+M` 记录时间戳要点，停录后自动生成同名 `_重点笔记.md`。
- **AI 音频工作站媒体库**：支持标题/会议号实时检索、平台筛选、磁盘余量预警、**一键提取 MP3**（方便导入 NotebookLM / 通义听悟）、在线编辑书签与视频连带笔记重命名。
- **系统级无感效率**：双击桌面快捷方式即时唤醒已在后台托盘运行的窗口、支持开机静默自启（`--minimized`）、支持 `Ctrl+Alt+R` / `Ctrl+Alt+M` / `Ctrl+Alt+H` 全局热键与 6 套内置科技配色实时切换。

### 2. 不打扰正常办公的无感体验
- **防画面遮挡**：基于 Windows Graphics Capture（WGC）窗口级捕获，其他软件完全盖在会议窗上方也能干净录屏（提供显示器捕获防黑屏回退）。
- **防声音串音**：基于 WASAPI 进程音频隔离（`wasapi_process_output_capture`），只采集目标会议进程声音，不录系统杂音（可选是否同时录麦克风）。
- **无感窗口调度**：自动入会锁定窗口后，自动将会议窗**置底（不最小化，保持后台渲染）并归还之前的工作窗口焦点**，或**自动移至扩展副屏 / 虚拟副屏**录屏。
- **防弹框遮挡**：录屏期间自动检测并点掉官方“正在录制 / Got it”提示弹框。

### 3. 赛博科技风 UI + 投屏画面实时预览
- **暗夜曜石 + 霓虹青蓝玻璃视觉**：配备旋转科技光环雷达、呼吸脉冲状态 LED、录屏动态跳动声波条、平滑滑动开关、页面淡入过渡动画与扫码激光扫描线。
- **独立「◉ 投屏画面实时预览」页**：实时查看 OBS 实际写入视频的画面，支持刷新并自由锁定三平台的任意独立投屏/共享屏幕窗口，内置**全黑帧自动告警**与一键保存截图。
- **系统托盘后台常驻**：关闭主窗口默认最小化至托盘运行，内置可折叠终端日志抽屉。

### 4. 开箱即用，不强依赖本机环境
- **绿色便携运行时自动补齐**：新电脑未安装 OBS 或 FFmpeg 时，在「⚙ 引擎设置与体检」点击**一键开箱补齐**，即可自动下载官方便携版 OBS Studio 与静态 FFmpeg 至同目录 `runtime/`（零注册表污染，不改动你原有的 OBS 配置）。
- **显卡编码自适配**：自动探测本机硬件并匹配最优编码器（NVIDIA `NVENC` / Intel `QSV` / AMD `AMF` / CPU `x264`）。
- **崩溃防丢片 & 防息屏**：先以 `.mkv` 录制，结束后用 FFmpeg `-c copy -movflags +faststart` 无损转封装为 `.mp4`；录屏期间自动阻止 Windows 息屏休眠。
- **本地安全加密**：可选账号密码与本地令牌通过 Windows DPAPI 绑定当前用户加密存储，绝不明文落盘。

---

## 快速开始

### 方式一：直接运行独立单文件 EXE（推荐）
无需安装 Python，直接双击打包生成的 `WeMeetAutoRecorder.exe` 即可运行（配置文件、数据库与日志自动保存在 `.exe` 同目录的 `data/` 与 `logs/`）。

### 方式二：源码运行
```powershell
# 1. 创建虚拟环境并安装依赖
python -m venv .venv
.\.venv\Scripts\pip.exe install PySide6 obsws-python uiautomation pywin32 psutil APScheduler pytest

# 2. 启动桌面客户端（或双击 run.bat / run_debug.bat）
.\.venv\Scripts\python.exe -m src.app
```

### 打包为独立单文件 EXE
```powershell
.\.venv\Scripts\python.exe build_exe.py
# 产物输出至 dist\WeMeetAutoRecorder.exe（约 49 MB）
```

### 运行自动化测试
```powershell
$env:QT_QPA_PLATFORM="offscreen"
.\.venv\Scripts\pytest.exe -v tests
```

---

## 项目结构

```text
├── src/
│   ├── app.py                  # 单实例入口与日志初始化
│   ├── core/
│   │   ├── bootstrap.py        # 开箱检测、显卡编码探测与绿色便携 OBS/FFmpeg 自动拉取
│   │   ├── orchestrator.py     # 多平台统一状态机、定时调度与散会自动停录
│   │   └── power.py            # Windows 录屏防息屏/防休眠守护
│   ├── platforms/
│   │   ├── parser.py           # 腾讯会议 / Zoom / Google Meet 智能链接与会议号解析
│   │   ├── zoom.py             # Zoom 桌面端探测与自动入会/消弹窗驱动
│   │   └── google_meet.py      # Google Meet（默认复用 Chrome/Edge 谷歌账号 + 可选隔离 CDP）
│   ├── wemeet/
│   │   ├── detector.py         # 腾讯会议（含 3.43 nxui）窗口与登录态探测
│   │   ├── controller.py       # 腾讯会议扫码登录直达、自动入会与弹窗消除
│   │   └── window_ops.py       # 窗口置底、副屏迁移与工作焦点还原
│   ├── recorder/
│   │   ├── obs_provisioner.py  # OBS 独立隔离配置档案与便携模式配置器
│   │   ├── obs_controller.py   # OBS WebSocket v5 窗口/进程音频捕获与预览控制
│   │   └── remuxer.py          # FFmpeg MKV -> MP4 秒级无损转封装
│   ├── storage/
│   │   ├── config.py           # 路径自动探测与配置持久化（兼容冻结 EXE）
│   │   ├── secrets.py          # Windows DPAPI 本地凭据加密
│   │   └── database.py         # SQLite 账号 / 任务 / 录屏媒体库仓库
│   └── ui/                     # PySide6 赛博科技风桌面界面、动效组件库与系统托盘
├── tests/                      # 21 项单元、集成与无头 UI 冒烟测试
├── build_exe.py                # PyInstaller 单文件 EXE 打包脚本
└── run.bat / run_debug.bat     # Windows 一键启动脚本
```
