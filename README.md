# 腾讯会议自动录屏桌面助手 (WeMeetAutoRecorder)

Windows 开箱即用桌面端工具：支持**定时 / 一键自动入会录屏**、**手动入会后台自动监听录屏**、**投屏画面实时预览**与**无感后台不打扰办公**，基于 OBS Studio 隔离引擎与 FFmpeg 无损转封装，支持自动探测 NVIDIA NVENC / Intel QSV / AMD AMF / CPU x264 最优编码。

## 核心特性

- **开箱即用，不强依赖本机环境**：内置开箱自检器；新电脑未安装 OBS 或 FFmpeg 时，可在「设置与环境体检」中**一键自动拉取绿色便携版 OBS Studio 与 FFmpeg** 到同目录 `runtime/`，零注册表污染。
- **不干扰正常办公**：
  - 采用 Windows Graphics Capture（WGC）窗口捕获，其他软件完全覆盖在腾讯会议上方也不影响画面录制；
  - 采用进程级音频隔离（`wasapi_process_output_capture`），只录 `wemeetapp.exe` 声音，不录微信/系统杂音；
  - 支持入会后**自动置底并归还之前的工作窗口焦点**，或**自动移至扩展副屏 / 虚拟副屏**录屏；
  - 支持自动点击关闭腾讯会议官方“正在录制”提示框，防止画面遮挡。
- **投屏画面实时预览**：独立「📺 投屏画面预览」页，可随时查看 OBS 实际录制的画面、自由切换锁定独立投屏窗口，并内置全黑画面自动告警。
- **崩溃防丢片**：以 `.mkv` 录制并在散会后用 FFmpeg 秒级无损转封装为 `.mp4` 保存至本地，录屏期间自动阻止 Windows 息屏休眠。
- **本地安全存储**：账号密码与本地令牌通过 Windows DPAPI 绑定当前用户加密存储，绝不明文落盘。

## 快速开始

- **直接运行单文件版**：双击打包生成的 `dist/WeMeetAutoRecorder.exe` 即可（配置文件与日志自动保存在 `.exe` 同目录的 `data/` 与 `logs/`）。
- **源码运行**：双击 [`run.bat`](run.bat)（排障查看控制台可用 [`run_debug.bat`](run_debug.bat)）。
- **自行打包成单文件 EXE**：
  ```powershell
  .\.venv\Scripts\python.exe build_exe.py
  ```

## 运行自动化测试

```powershell
$env:QT_QPA_PLATFORM="offscreen"
.\.venv\Scripts\pytest.exe -v tests
```
