# DragonDive R3：快速安装与体验

[English](fork-quickstart.md) · [仓库首页](../README.zh-CN.md) · [发布页](https://github.com/malonginshanghai/MiniSkydive/releases)

这是基于 [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive) 0.2.0 的 malonginshanghai 社区增强分支。保留原作者、论文、开源许可与评测归属，不是 OpenAI 官方产品。

## 1. 增强功能有哪些？

**R3 · DragonDive —— 桌面准确度、屏幕定位与多任务升级**

- **更名为 DragonDive**：macOS / Windows / Linux / Android 应用名、界面、启动脚本与文档统一改名；内部 Python 包仍为 `skydive_agent`、命令行仍为 `skydive-agent`，保持旧配置兼容。
- **结构化屏幕证据**：macOS 原生端采集辅助功能（AX）控件，并用 Apple Vision OCR 补充画面文字。规划器可执行带名称的点击（`click X Y target="..."`）、`activate "完整名称"`，以及 `expect_ui="..."` 结果校验。
- **一次一个桌面动作**（默认 `verify_each_action = true`）：每个桌面操作后先用新截图核对，再规划下一步；具名点击会校验当前窗口、位置与真实控件名称，过期目标会被拦截，重复/失败操作由本机识别。
- **本地意图护栏与确定性启动**：停止指令本地中止；明确的只读问答保持只回答；有歧义的请求先短问澄清；明确的单步“打开/切换到某应用”本地核对成功，不调用模型。
- **macOS 近讲麦克风过滤**（关闭 / 轻度 / 近讲 / 严格，默认近讲），以及普通话 VAD 首音预留（160 ms）与停顿（620 ms）优化。
- **任务中心 + 每鼠标独立任务**：可给 M1–M8 并行分配独立目标、逐任务停止，并在悬浮栏查看各任务阶段与进度；内置**本地 Mahjong !! 配对执行器**，识别与配对在本机完成，过程中不调用模型。
- **准确度优先默认值**：32K 上下文、`max_history_images = 2`、JPEG 质量 75、屏幕监听仅在明确请求后启用、不做半句提前动作、工作流回放默认关闭（`workflow_cache_enabled = false`，已有缓存保留）。
- 详细规则与阈值见 [桌面语音与操作验证](desktop-accuracy.zh-CN.md)。
- 早期版本能力仍保留：1–8 个虚拟光标、普通话识别 + 个人姓名同音词典（`桑总`/`张总` 纠错）、省 token 请求门控、可选工作流回放缓存、DeepSeek 无思考快速通道、历史截图窗口、连续多动作突发、`[SPEED]` / `[USAGE]` 日志。实际速度与模型兼容性取决于服务、网络和任务，不承诺固定倍率。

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
git switch --detach fork-v0.2.0-r3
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

也可配置本地 `.env.local`（已加入 gitignore），绝不提交或公开 API Key。普通话 ASR 默认 `[asr] language = "zh"`，英文使用时选择相应支持语言；在 `config.toml` 设置 `[agent] cursor_count = 1..8`、`cursor_scheduler = "round_robin"` 与 `[context] max_history_images = 2`。使用 SOCKS 代理时，本版本已补齐 HTTPX 可选依赖。离线演示无需配置任何 API 或代理。

macOS：`./start_app.sh doctor` 检查服务和权限，`./start_app.sh stop` 退出程序及后台服务；按 Esc 中断当前任务，连续两次 Esc 暂停监听。启用持续屏幕录制和麦克风前，请先阅读源码并选择信任的数据服务。截图与语音可能发送给配置的模型供应商，本地历史也可能包含敏感数据。建议使用无敏感内容的测试环境，重要操作需人工核对。

## 5. 发布与验证范围

实际测试结果请看[发布说明](https://github.com/malonginshanghai/MiniSkydive/releases)。正式源码发布不等同于已签名、公证的 macOS DMG 或已构建的 Windows/Linux/Android 安装包；离线演示无需账户、权限、网络或 API Key。
