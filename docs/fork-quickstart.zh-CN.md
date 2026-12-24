# MiniSkydive 增强分支 R2：快速安装与体验

[English](fork-quickstart.md) · [仓库首页](../README.zh-CN.md) · [发布页](https://github.com/malonginshanghai/MiniSkydive/releases)

这是基于 [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive) 0.2.0 的 malonginshanghai 社区增强分支。保留原作者、论文、开源许可与评测归属，不是 OpenAI 官方产品。

## 1. 增强功能有哪些？

**R2 · 本地算法提速（不增加模型调用）**

- **工作流回放缓存**（`agent/workflow_cache.py`）：干净完成的任务会记录为工作流（归一化指令、起止画面 32×18 灰度指纹、有序动作链）。在画面一致时重复同一指令，毫秒级本地回放动作链，并用终点画面指纹校验；不匹配即失效并交回正常模型流程。删除、支付、提交、关闭等破坏性指令永不缓存、永不回放。缓存位于 `<runs_dir>/workflow_cache.json`（LRU 64 条），日志输出 `[REPLAY] HIT … llm_calls=0`。
- **DeepSeek 无思考快速通道**（动作请求 `reasoning_effort: "none"`、反思 `minimal`）、**历史截图上限**（`max_history_images = 3`）、**确定性连续动作突发**、**`reflect_mode = "fast"`**，以及含 `prompt_cache=<hit>/<prompt>` 的 `[SPEED]` 日志。
- 实际速度与模型兼容性取决于服务、网络和任务，不承诺固定倍率。

**R1 已有**

- **多虚拟光标**：1–8 个带标签的虚拟光标，共用一个真实鼠标；轮询调度将点击、输入、回车作为完整动作组执行。
- **普通话优先**：本地语音识别增加音频预处理、中文指令词纠错。
- **代理兼容**：HTTPX 依赖补足 SOCKS 支持。

## 2. 中英文演示

- 上游原作者：[中文视频](https://youtu.be/d3icdHYXgNI) · [English video](https://youtu.be/8TUHeB0NAtU)。这两段是上游的演示，并非本增强版本录屏。
- **本分支离线交互演示**：下载发布页 Source code (zip)，解压后用浏览器打开 [fork-demo.html](fork-demo.html)。可以切换中英文、播放、暂停、单步、重置。轨迹来自真实 Python 解析器和协调器，使用记录执行器，不操控电脑，不测真实延迟。
- 实际复现：安装源码环境后运行：
  ```bash
  python examples/demo_cursors.py --lang zh
  python examples/demo_cursors.py --lang en
  ```
  若使用安装脚本创建的隔离环境，将 `python` 换为 `.venv/bin/python`（Windows：`.venv\Scripts\python.exe`）。
- 在自己的桌面体验时只打开**空白测试表格**，可以说：“让三个光标分别填写名称、数量、状态三列表头。”再说“停止”。三个光标共用一个真实鼠标，需由调度器串行执行；实际结果与配置的模型及操作系统有关。

## 3. 安装增强分支

### macOS（推荐 macOS 14+，Apple Silicon 或 Intel）

需要 Git、Xcode 命令行工具、Python 3.11+（或 uv），安装依赖及语音模型可能需要联网，正式使用需有权限的模型 API。

```bash
xcode-select --install   # 如果尚未安装命令行工具
git clone https://github.com/malonginshanghai/MiniSkydive.git
cd MiniSkydive
git switch --detach fork-v0.2.0-r2
./install.sh
cp .env.example .env.local   # 首次配置；不要覆盖已有配置
./start_app.sh
```

也可在发布页下载源码 ZIP，解压后在目录内执行安装和启动命令。首次安装命令行工具时，请等待系统安装完成再继续。确有使用需求时，在系统设置 → 隐私与安全性授权麦克风、辅助功能、屏幕录制。进入 Settings → API & Model 配置自己的模型，不包含现成 API Key。

### Windows / Linux（预览）

请先克隆本分支并切换到相同发布标签。

- Windows 10/11 x64：运行 `windows\install_windows.bat`，再运行 `windows\start_windows.bat`。[Windows 详细说明](windows.zh-CN.md)。
- Linux x86_64：运行 `./linux/install_linux.sh`，再运行 `./linux/start_linux.sh`。[Linux 详细说明及系统依赖](linux.zh-CN.md)。
- Android 11+ / ADB：[手机控制说明](phone.zh-CN.md)。原指南的 APK 是上游版本，本分支尚未验证手机端独立行为。
- MCP / Skill：[插件入口](../plugin/skydive-computer-use)。

原版 DMG、EXE、RUN、APK 位于[上游发布页](https://github.com/MiG-NJU/MiniSkydive/releases)，除非上游合并本分支增强，不能把上游安装包当成本分支版本。

## 4. 配置和验证

打开设置中的 API & Model（或悬浮栏齿轮），选协议，再填写自己有权限使用的 API 地址、模型及 Token。HTTP VLM 模型需要支持图片输入；OpenAI Realtime、Gemini Live 使用独立的 WebSocket 协议。模型服务可能收费，本地 ASR 免费识别语音不代表整个模型 API 免费。

也可配置本地 `.env.local`（已加入 gitignore），绝不提交或公开 API Key。普通话 ASR 默认 `[asr] language = "zh"`，英文使用时选择相应支持语言；在 `config.toml` 设置 `[agent] cursor_count = 1..8`、`cursor_scheduler = "round_robin"` 与 `[context] max_history_images = 3`。使用 SOCKS 代理时，本版本已补齐 HTTPX 可选依赖。离线演示无需配置任何 API 或代理。

macOS：`./start_app.sh doctor` 检查服务和权限，`./start_app.sh stop` 退出程序及后台服务；按 Esc 中断当前任务，连续两次 Esc 暂停监听。启用持续屏幕录制和麦克风前，请先阅读源码并选择信任的数据服务。截图与语音可能发送给配置的模型供应商，本地历史也可能包含敏感数据。建议使用无敏感内容的测试环境，重要操作需人工核对。

## 5. 发布与验证范围

实际测试结果请看[发布说明](https://github.com/malonginshanghai/MiniSkydive/releases)。正式源码发布不等同于已签名、公证的 macOS DMG 或已构建的 Windows/Linux/Android 安装包；离线演示无需账户、权限、网络或 API Key。
