<div align="center">
  <a href="https://miniskydive.github.io"><img src="assets/banner.png" width="100%" alt="DragonDive — 对 OpenAI Skydive 的开源探索" /></a>
  <p><strong>You Speak, I Act</strong> — 开源的 Skydive 风格桌面 Agent</p>
  <p><strong>macOS · Windows · Linux · Android Phone · MCP/Skill</strong></p>
  <p><sub>💡 <strong>平台体验说明：</strong>目前仅 <strong>macOS</strong> 原生端支持最佳完整体验，其他系统版本（<strong>Windows · Linux · Android</strong>）目前仅供预览体验。</sub></p>
  <p>
    <a href="https://arxiv.org/pdf/2612.35593"><img src="https://img.shields.io/badge/arXiv-2612.35593-b31b1b?style=flat-square&logo=arxiv&logoColor=white" alt="arXiv 论文 (2612.35593)" /></a>
    <a href="skydive-arena/README.zh-CN.md"><img src="https://img.shields.io/badge/Benchmark-Skydive--Arena%20(13%20Tasks)-ea580c?style=flat-square&logo=googlechrome&logoColor=white" alt="Skydive-Arena 评测基准" /></a>
    <br />
    <a href="https://github.com/MiG-NJU/MiniSkydive/releases/latest/download/MiniSkydive-macOS-arm64.dmg"><img src="https://img.shields.io/badge/macOS-.dmg-0ea5e9?style=flat-square&logo=apple&logoColor=white" alt="macOS App (.dmg)" /></a>
    <a href="docs/windows.zh-CN.md"><img src="https://img.shields.io/badge/Windows-.exe-0078d4?style=flat-square&logo=windows11&logoColor=white" alt="Windows App (.exe)" /></a>
    <a href="docs/linux.zh-CN.md"><img src="https://img.shields.io/badge/Linux-.run-f59e0b?style=flat-square&logo=linux&logoColor=white" alt="Linux App (.run)" /></a>
    <a href="https://github.com/MiG-NJU/MiniSkydive/releases/latest/download/MiniSkydive-Android.apk"><img src="https://img.shields.io/badge/Phone-Android%20(.apk)-65a30d?style=flat-square&logo=android&logoColor=white" alt="Android Phone" /></a>
    <a href="plugin/skydive-computer-use"><img src="https://img.shields.io/badge/Skill-MCP%20%2F%20SKILL.md-7c3aed?style=flat-square" alt="MCP Plugin & Skill" /></a>
    <br />
    <a href="#开放模型配置url--model--token"><img src="https://img.shields.io/badge/API-HTTP%20VLM%20%C2%B7%20OpenAI%20Realtime%20%C2%B7%20Gemini%20Live-334155?style=flat-square" alt="HTTP VLM & Realtime API" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache%202.0-475569?style=flat-square" alt="Apache-2.0 License" /></a>
    <a href="#交流群"><img src="https://img.shields.io/badge/WeChat-%E4%BA%A4%E6%B5%81%E7%BE%A4-07c160?style=flat-square&logo=wechat&logoColor=white" alt="加入 DragonDive 微信交流群" /></a>
  </p>

  <p>
    <a href="README.md">English</a> &nbsp;|&nbsp; <strong>简体中文</strong>
  </p>
</div>

## DragonDive · macOS 模型选择

在悬浮栏点钥匙，选择国内或国际模型，填入对应的 API Key 并保存。接口地址和模型 ID 自动填写，密钥按服务独立保存。[下载当前主分支源码](https://github.com/malonginshanghai/MiniSkydive/archive/refs/heads/main.zip) · [模型清单与配置说明](docs/model-setup.md)

## 本分支 · DragonDive R3

**[下载 DragonDive R3 正式版本](https://github.com/malonginshanghai/MiniSkydive/releases/tag/fork-v0.2.0-r3)** | [中文快速安装](docs/fork-quickstart.zh-CN.md) | [English guide](docs/fork-quickstart.md) | [版本说明](docs/fork-release-notes.md)

- **DragonDive R3 —— 桌面准确度、屏幕定位与多任务升级**（首个以 DragonDive 名称发布的版本；应用/界面/脚本/文档已从 MiniSkydive 更名，Python 包名 `skydive_agent` 保留以兼容旧配置）：
  - 原生辅助功能（AX）+ Apple Vision OCR 结构化屏幕证据、带名称的点击目标（`click X Y target="..."`）、`activate "名称"` 与 `expect_ui` 结果校验；`verify_each_action = true` 时每步桌面操作后用新截图核对再规划下一步；
  - 本地意图护栏（停止指令 / 只读问答 / 歧义澄清）、确定性单步打开应用、macOS 近讲麦克风过滤、普通话 VAD 预留首音与长停顿优化；
  - **任务中心 + 每鼠标独立任务**（M1–M8 并行分配、逐任务停止、悬浮栏进度），以及内置**本地 Mahjong !! 配对执行器**（配对过程零模型调用）；
  - 准确度优先默认值：32K 上下文、`max_history_images = 2`、JPEG 质量 75、屏幕监听需明确请求、不做半句提前动作、工作流回放保留但默认关闭。
  - 详细说明见 [桌面语音与操作验证](docs/desktop-accuracy.zh-CN.md)。
- 继承早期版本能力：1–8 个虚拟光标（轮询原子动作组）、普通话识别优化 + 个人姓名同音词典（`桑总`/`张总` 纠错）、省 token 请求门控 + `[USAGE]` 用量日志、**工作流回放缓存**、**DeepSeek 无思考快速通道**、历史截图窗口、连续多动作突发、`reflect_mode="fast"` 与 prompt-cache 可观测日志。
- [中英文离线交互演示](docs/fork-demo.html)（下载源码后用浏览器打开），或[运行实际解析器与调度器示例](examples/demo_cursors.py)。使用合成数据与记录执行器，不读取真实桌面、不测速。
- 下方原始视频、论文、评测及安装包属于 **[上游 MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive)**。源码安装请克隆本仓库；上游安装包不等同本增强版本。完整保留上游 Apache-2.0 许可与署名。

<p align="center">
  [<a href="https://miniskydive.github.io">🌐 项目主页</a>] &nbsp;|&nbsp; [<a href="https://arxiv.org/pdf/2612.35593">📄 论文 (arXiv)</a>] &nbsp;|&nbsp; [<a href="skydive-arena/README.zh-CN.md">🏟️ Skydive-Arena 评测基准</a>]
  <br />
  [<a href="https://youtu.be/d3icdHYXgNI">📽️ 演示视频（中文）</a>] &nbsp;|&nbsp; [<a href="https://youtu.be/8TUHeB0NAtU">📽️ Demo Video (English)</a>]
</p>
<p align="center">
  
https://github.com/user-attachments/assets/1f8a1316-9ca6-4552-9b19-08eb231611d2

</p>

<p align="center">
  <b>🔊 请开启声音，以享受完整体验!</b>
</p>

<br />

<p align="center">
  <img src="assets/framework.zh-CN.svg" alt="DragonDive 核心能力" width="100%" />
</p>

<br />

## 方法架构

<p align="center">
  <img src="assets/method.zh-CN.svg" alt="DragonDive 方法架构图" width="100%" />
</p>

- **实时流式交互（话未说完先动手）**：持续监听语音与屏幕变化——话没说完即可提前开始动作，屏幕出现新状态自动触发响应，随时开口就能打断。
- **快执行 + 慢思考**：快模式跳过思维链，直接执行桌面操作与实时回复；慢思考模式负责检查任务是否真正完成、回溯历史画面与调用命令行工具，且思考期间后台持续记录屏幕变化，不漏掉动态画面。
- **Computer Memory（跨软件长程记忆）**：**记忆的边界，在于电脑的边界**——打破软件壁垒，电脑上访问过的网页、本地文件、文档、聊天、终端与 IDE 内容都能按时间段随时回溯。

<br />

## Skydive-Arena 实时交互基准

<p align="center">
  <a href="skydive-arena/README.zh-CN.md"><img src="assets/skydive-arena-overview.png" alt="Skydive-Arena 概览图" width="100%" /></a>
</p>

传统离线桌面基准在模型思考时冻结环境状态，而流式语音基准则不包含鼠标键盘 GUI 操控。为填补这一评测空白，我们构建了 [**Skydive-Arena**](skydive-arena/README.zh-CN.md) —— 涵盖 **5 大诊断能力维度**（**A: 动态视觉**、**B: 音视频协同**、**C: 实时协作**、**D: 长程记忆**、**E: 综合挑战**）、共 **13 项实时交互任务** 的受控桌面评测基准。每项任务均由**非阻塞世界时钟（Non-Blocking World Clock）**驱动连续视觉物理运动与预合成中英双语音频流，采用统一黑盒「屏幕+音频输入 / 鼠标+键盘输出」接口、人工校准多级难度阶梯与**千分制客观程序化判分**。

- **本地体验与标准化评测**：全部 13 款交互环境（含 WebGL 2 + MuJoCo 三维物理引擎与 Univer 电子表格）支持浏览器 **100% 离线直接打开运行**（`open skydive-arena/index.html`），内置标准化模型提示词生成与千分制 JSON 结算导出（详见 [**`skydive-arena/`**](skydive-arena/README.zh-CN.md)）。

<br />

## 实验定量对比

我们围绕实时人机桌面协作所需的三大核心能力对 **DragonDive** 进行了系统评测：复杂桌面任务执行（**OSWorld-Verified**）、实时交互控制（[**Skydive-Arena**](skydive-arena/README.zh-CN.md)）与主动流式交互（**OmniInteract**）。为公平隔离系统架构与基座模型能力，DragonDive、Baseline CUA（标准多轮动作前慢思考基线）、Freefall 与 Open-Skydive 统一共享 **DeepSeek-V4.1-Flash** 基座。

### 1. 复杂桌面任务执行（`OSWorld-Verified`）

*在 1920×1080 分辨率与严格 30 步上限（30-step budget，基于轻量级 DeepSeek-V4.1-Flash 纯视觉截图操控）下评测全部 360 个 Ubuntu 桌面任务，报告平均任务得分（Avg）、严格二值成功率（SR）与平均步数（Avg Steps）。*

| 方法 | 类型 | Avg (%) ↑ | SR (%) ↑ | Avg Steps ↓ |
| :--- | :--- | :---: | :---: | :---: |
| Baseline CUA | System-2 慢思考 CUA | 47.2 | 46.7 | 20.6 |
| GUI-Owl-1.5-32B | System-2 慢思考 CUA | 39.2 | 38.6 | 28.2 |
| OpenCUA-72B | System-2 慢思考 CUA | 30.1 | 29.4 | **16.8** |
| Freefall | 实时 CUA | 19.4 | 19.2 | 26.4 |
| Open-Skydive | 实时 CUA | 14.4 | 14.2 | 27.3 |
| Qwen3-Omni-30B | 全双工 / 全模态模型 | 5.0 | 5.0 | 28.7 |
| MiniCPM-o 4.5 | 全双工 / 全模态模型 | 0.3 | 0.3 | 29.8 |
| **DragonDive (Ours)** | **免训练全双工桌面智能体** | **47.5** | **47.2** | **16.8** |

### 2. 实时交互控制（[`Skydive-Arena`](skydive-arena/README.zh-CN.md)）

*每项任务千分制程序化判分；加粗表示开源方法最优成绩（全部 13 项逐题得分详见 [`skydive-arena/README.zh-CN.md`](skydive-arena/README.zh-CN.md)）。*

| 方法 | 平均分 ↑ | A: 动态视觉 | B: 音视频协同 | C: 实时协作 | D: 长程记忆 | E: 综合挑战 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| *Skydive（闭源专有系统）* | *814.7* | *742.0* | *787.3* | *955.0* | *991.0* | *713.2* |
| Baseline CUA | 342.8 | 316.5 | 47.7 | 594.0 | 589.5 | 328.2 |
| GUI-Owl-1.5-32B | 61.9 | 97.5 | 61.3 | 28.5 | 85.0 | 49.8 |
| OpenCUA-72B | 33.2 | 65.5 | 42.3 | 34.0 | 16.0 | 18.2 |
| Freefall | 200.4 | 202.0 | 3.3 | 538.5 | 208.5 | 174.2 |
| Open-Skydive | 226.8 | 214.0 | 95.3 | 524.0 | 173.5 | 209.8 |
| Qwen3-Omni-30B | 45.8 | 57.5 | 43.3 | 111.0 | 29.5 | 17.5 |
| MiniCPM-o 4.5 | 12.3 | 19.5 | 0.0 | 35.5 | 0.0 | 12.5 |
| **DragonDive (Ours)** | **453.0** | **335.5** | **158.3** | **784.5** | **740.0** | **423.5** |

### 3. 主动流式多模态交互（`OmniInteract`）

*`†` 表示 OmniInteract 论文公布的官方参考指标。*

| 方法 | Global ↑ | 1Q1A | Proactive | Nested | Multi-Turn | Realtime | NCCS | Latency (ms) ↓ |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Baseline CUA | 0.4158 | 0.5187 | 0.3450 | 0.5191 | 0.5186 | **0.5733** | 0.0790 | 1,786 |
| Freefall | 0.4023 | 0.5025 | 0.3238 | 0.5254 | 0.4953 | 0.5450 | 0.0802 | 977 |
| Open-Skydive | 0.4911 | 0.6129 | 0.7894 | 0.5736 | 0.6252 | 0.5706 | 0.1107 | 1,001 |
| Qwen3.5-Omni Flash Realtime† | 0.3230 | 0.4010 | 0.1080 | 0.3790 | – | 0.5240 | 0.0120 | – |
| Gemini 2.5 Flash Live† | 0.3440 | 0.4280 | 0.1210 | 0.3980 | – | 0.5530 | 0.0010 | – |
| AURA† | 0.3630 | 0.4670 | 0.5490 | 0.5960 | – | 0.3760 | 0.2700 | – |
| Qwen3-Omni-30B | 0.3649 | 0.4845 | 0.6331 | 0.4678 | 0.4890 | 0.4397 | 0.0739 | 1,875 |
| MiniCPM-o 4.5 | 0.3445 | 0.4209 | 0.6662 | 0.5753 | 0.3695 | 0.2700 | 0.2869 | 897 |
| **DragonDive (Ours)** | **0.4940** | **0.6755** | **0.8284** | **0.8072** | **0.6307** | 0.5620 | **0.5309** | **865** |

<br />

## 开放模型配置（URL / Model / Token）

全面兼容**任意 OpenAI 格式 HTTP 视觉大模型**、**OpenAI Realtime 双向 WebSocket 接口**与 **Google Gemini Live 原生实时音视频流接口**，并提供可开关的**虚拟 AI 鼠标光标（`↖ AI` 平滑滑行指示器）**：

| 配置方式 | 使用方法 |
| :--- | :--- |
| **桌面端 App 界面（`macOS` / `Windows` / `Linux`）** | 点击悬浮栏右侧 **`⚙`**（或 macOS **Settings → API &amp; Model**）→ 选择 **HTTP VLM**、**OpenAI Realtime** 或 **Gemini Live**，按需开关 **Virtual AI Cursor**，填写 **URL**、**Model** 与 **API Token** → **Save &amp; Apply**（免重启实时热切） |
| **本地 `.env.local`** | `cp .env.example .env.local` 并配置 `SKYDIVE_API_BASE_URL`、`SKYDIVE_MODEL`、`SKYDIVE_API_TOKEN`（已被 Git 忽略） |
| **项目 [`config.toml`](config.toml)** | 直接编辑 `[llm]` 与 `[agent]` 中的 `dialect`（`deepseek` / `openai_realtime` / `gemini_live`）、`base_url`、`model`、`virtual_cursor` |
| **运行时 HTTP 接口** | 无需重启，通过 `GET` / `POST http://127.0.0.1:8790/v1/config` 动态热切换 |

```bash
# 示例 1：常规 HTTP 视觉推理模型（/v1/chat/completions）+ 虚拟 AI 鼠标
curl -X POST http://127.0.0.1:8790/v1/config \
  -H "Content-Type: application/json" \
  -d '{
    "dialect": "deepseek",
    "url": "https://api.example.com/v1",
    "model": "your-vision-model",
    "token": "REPLACE_WITH_VISION_API_KEY",
    "virtual_cursor": true,
    "asr": { "mode": "local" }
  }'

# 示例 2：全双工 OpenAI Realtime 接口（或将 dialect 设为 "gemini_live" 切换 Gemini Live）
curl -X POST http://127.0.0.1:8790/v1/config \
  -H "Content-Type: application/json" \
  -d '{
    "dialect": "openai_realtime",
    "url": "wss://api.openai.com/v1/realtime",
    "model": "gpt-4o-realtime-preview",
    "token": "REPLACE_WITH_OPENAI_API_KEY",
    "virtual_cursor": true
  }'
```

> **模型与协议说明：**
> - **HTTP 视觉推理大模型（`dialect: "deepseek"`）**：兼容任意支持图像输入（`image_url`）的 OpenAI `/v1/chat/completions` 多模态接口。
> - **全双工 Realtime 流式接口（`openai_realtime` / `gemini_live`）**：原生支持 **OpenAI Realtime API**（`/v1/realtime`）与 **Google Gemini Live API**（`BidiGenerateContent`，如 `gemini-2.0-flash-live-001`，内置 `contextWindowCompression` 与 `sessionResumption` 长会话续接），自动适配 Windows 系统代理（Clash / v2rayN）。
> - **语音识别模型（ASR）**：默认内置本地 `SenseVoice-Small int8` 流式语音模型（零 API Key 开箱即用），也支持随时切换 **Remote API**（使用原生 Realtime 语音流模式时音频直连实时大模型，无需额外 ASR）。

<br />

## 快速开始

> **平台体验说明：** 目前 **macOS** 原生端支持最佳完整体验（SwiftUI + ScreenCaptureKit + Metal 原生图层）；**Windows、Linux 与 Android** 等其他系统版本目前**仅供尝鲜体验**，仍在持续迭代完善中，欢迎反馈与共建。

<div align="center">
<table>
  <tr>
    <td align="center" width="20%">
      <img src="assets/platforms/macos.svg" width="38" height="38" alt="macOS" /><br />
      <strong>macOS</strong><br />
      <sub>★ 最佳体验（推荐）</sub><br />
      <a href="https://github.com/MiG-NJU/MiniSkydive/releases/latest/download/MiniSkydive-macOS-arm64.dmg">Apple 芯片 (.dmg)</a> · <a href="https://github.com/MiG-NJU/MiniSkydive/releases/latest/download/MiniSkydive-macOS-x86_64.dmg">Intel (.dmg)</a>
    </td>
    <td align="center" width="20%">
      <img src="assets/platforms/windows.svg" width="38" height="38" alt="Windows" /><br />
      <strong>Windows</strong><br />
      <sub>仅供体验（Preview）</sub><br />
      <a href="https://github.com/MiG-NJU/MiniSkydive/releases/latest/download/MiniSkydive-Windows-x64-Setup.exe">Windows 10/11 (.exe)</a> · <a href="docs/windows.zh-CN.md">指南</a>
    </td>
    <td align="center" width="20%">
      <img src="assets/platforms/linux.svg" width="38" height="38" alt="Linux" /><br />
      <strong>Linux</strong><br />
      <sub>仅供体验（Preview）</sub><br />
      <a href="https://github.com/MiG-NJU/MiniSkydive/releases/latest/download/MiniSkydive-Linux-x86_64.run">Linux x86_64 (.run)</a> · <a href="docs/linux.zh-CN.md">指南</a>
    </td>
    <td align="center" width="20%">
      <img src="assets/platforms/android.svg" width="38" height="38" alt="Phone" /><br />
      <strong>Phone</strong><br />
      <sub>仅供体验（Android / ADB）</sub><br />
      <a href="https://github.com/MiG-NJU/MiniSkydive/releases/latest/download/MiniSkydive-Android.apk">Android (.apk)</a> · <a href="docs/phone.zh-CN.md">指南</a>
    </td>
    <td align="center" width="20%">
      <img src="assets/platforms/plugin.svg" width="38" height="38" alt="Skill & Plugin" /><br />
      <strong>Skill / Plugin</strong><br />
      <sub>✓ MCP 与通用 Skill</sub><br />
      <a href="plugin/skydive-computer-use">MCP 插件</a> · <a href="plugin/skydive-computer-use/skills/skydive-computer-use/SKILL.md">SKILL.md</a>
    </td>
  </tr>
</table>
</div>

**方式一 · 上游原版桌面端安装包（macOS `.dmg` / Windows `.exe` / Linux `.run`）**

- **macOS 14+（Apple Silicon 与 Intel）**：下载 [**`MiniSkydive-macOS-arm64.dmg`**](https://github.com/MiG-NJU/MiniSkydive/releases/latest/download/MiniSkydive-macOS-arm64.dmg)（Apple 芯片）或 [**`MiniSkydive-macOS-x86_64.dmg`**](https://github.com/MiG-NJU/MiniSkydive/releases/latest/download/MiniSkydive-macOS-x86_64.dmg)（Intel 芯片），将 `MiniSkydive.app` 拖入 **应用程序（Applications）** 打开，在 **Settings → API &amp; Model** 中配置模型即可（语音识别默认内置本地 `SenseVoice-Small int8`）。
- **Windows 10/11 (x64)**：下载 [**`MiniSkydive-Windows-x64-Setup.exe`**](https://github.com/MiG-NJU/MiniSkydive/releases/latest/download/MiniSkydive-Windows-x64-Setup.exe)（或免安装绿色包 [`.zip`](https://github.com/MiG-NJU/MiniSkydive/releases/latest/download/MiniSkydive-Windows-x64.zip)）双击安装启动，点击底部悬浮栏 **`⚙`** 即可一键切换 **HTTP VLM / OpenAI Realtime / Gemini Live**、填入 API Key 并开关**虚拟 AI 鼠标**（详见 [Windows 指南](docs/windows.zh-CN.md)）。
- **Linux (x86_64)**：下载 [**`MiniSkydive-Linux-x86_64.run`**](https://github.com/MiG-NJU/MiniSkydive/releases/latest/download/MiniSkydive-Linux-x86_64.run)（或便携包 [`.tar.gz`](https://github.com/MiG-NJU/MiniSkydive/releases/latest/download/MiniSkydive-Linux-x86_64.tar.gz)），执行 `chmod +x MiniSkydive-Linux-x86_64.run && ./MiniSkydive-Linux-x86_64.run` 即可一键安装（详见 [Linux 指南](docs/linux.zh-CN.md)）。

**方式二 · 从源码编译运行**

**环境要求：** macOS 14+（支持 Apple Silicon 与 Intel）、Xcode Command Line Tools（`xcode-select --install`）、Python 3.11+（或 `uv`），以及任意**支持视觉输入**的 OpenAI 兼容大模型 API。

```bash
git clone https://github.com/malonginshanghai/MiniSkydive.git
cd MiniSkydive

# 1. 一键安装依赖并编译原生 macOS 应用
./install.sh

# 2. 配置 API Base URL、Model 与 Token（也可启动后直接在 App 界面填写）
cp .env.example .env.local

# 3. 启动 DragonDive
./start_app.sh
```

> 首次启动请在 **系统设置 → 隐私与安全性** 中授予 `DragonDive` 的 **麦克风**、**辅助功能** 和 **屏幕录制** 权限。（通过 `.dmg` 安装请先拖入 **应用程序**；如首次打开遇到 macOS 未公证安全提示，前往 **系统设置 → 隐私与安全性** 底部点击 **「仍要打开」**，或终端执行 `xattr -cr /Applications/DragonDive.app` 即可。）

<br />

## 快捷键与常用命令

| 快捷键 | 功能 | 命令 | 说明 |
| :--- | :--- | :--- | :--- |
| `Esc` | 清除屏幕标注并退出绘画模式，或中止当前任务 | `./start_app.sh` | 启动桌面助手与本地服务 |
| `Esc × 2` | 暂停 7×24 监听 | `./start_app.sh doctor` | 检查接口连通性与系统权限 |
| `⌃Space` | 静音 / 恢复麦克风 | `./start_app.sh stop` | 停止应用与本地服务 |
| `⌥Space` | 显示 / 隐藏控制面板 | `.venv/bin/pytest -v` | 运行测试套件 |
| `⌥D` | 开启 / 退出屏幕绘画模式 | `./app/scripts/bundle.sh` | 重新构建 macOS 应用 |

点击悬浮栏上的画笔图标（或按 `⌥D`），即可开启 Metal 屏幕绘画、切换画笔与荧光笔、更改颜色、清除墨迹，或按需开启将回复同步到底部字幕条。显式 `caption` 指令始终通过底部字幕条呈现（macOS 26 使用液态玻璃效果，macOS 14–15 使用模糊背景），默认保留原有悬浮栏回复卡片交互。

试试说「在屏幕上圈出这个按钮」来标注屏幕，或者说「在 Freeform 里画一个圆」来操作画板。说「清除画笔」即可清除屏幕标注。

<br />

## R2 提速要点（本地算法 + 请求优化）

> **R3 默认值说明：** R3 默认优先保证准确度——`verify_each_action = true`、`workflow_cache_enabled = false`、`early_action_on_partial = false`、`max_history_images = 2`、`jpeg_quality = 75`、`max_tokens = 32768`。以下提速能力仍保留，可在 `config.toml` 中按需开启。

模型本身的延迟是固定的，因此本分支同时用**本地算法**减少所需的大模型往返次数：

- **工作流回放缓存（`agent/workflow_cache.py`，零模型调用）**：每个干净完成的任务都会保存为一个紧凑工作流——归一化后的指令文本、起始与结束画面的灰度指纹（32×18，已遮罩菜单栏/悬浮条）、以及有序的鼠标/键盘动作链。当用户在画面一致时重复同一指令，动作链会在本地毫秒级回放；结束前用终点画面指纹与记录值校验，只有匹配才报告完成；若不匹配则当场失效，并从真实画面状态交回正常模型流程。删除、支付、提交、关闭等破坏性/不可逆指令永不缓存、永不回放。缓存位于 `<runs_dir>/workflow_cache.json`（LRU，最多 64 条），日志输出 `[REPLAY] HIT … llm_calls=0` / `[REPLAY] recorded …`。
- **画面状态感知复用**：新截图与上一帧差异 < 1.5% 时复用旧帧，不重复上传 JPEG，保持前缀缓存命中率。
- **流式动作执行**：模型仍在生成动作突发时即逐行解析并交给执行器，指针移动与生成重叠。
- **投机提前动作**（默认关闭，可配 `early_action_on_partial = true`）：`open_app` / `open_url` / 清除悬浮层等安全准备动作可在语音尚未结束时提前触发。
- **DeepSeek 无思考快速通道**：访问 `api.deepseek.com` 时，动作请求使用顶层 `reasoning_effort: "none"`，反思默认 `minimal`；自建 vLLM/SGLang 仍走 `chat_template_kwargs`。
- **历史截图窗口**（`[context] max_history_images`，R3 默认 `2`）：每次请求只上传最新 N 张截图，旧图替换为文字占位，上传/预填延迟不再随会话增长。
- **连续多动作突发 + `reflect_mode = "fast"`**（`verify_each_action = false` 时启用）：一次回合下发完整确定性动作链；仅当快速模型已看到最新截图且干净地以 `done` 结束时才跳过慢验证。
- **可观测性**：`[SPEED]` 日志含 `ttft`、动作时间、回合墙钟时间与 `prompt_cache=<hit>/<prompt>`；`[agent]` 下可调 `workflow_cache_enabled` 及三个相似度阈值（默认 0.92 / 0.93 / 0.88）。

<br />

## 交流群

微信扫描群二维码加入 DragonDive 交流群：交流 3 群（2026 年 12 月 30 日前有效）或交流 2 群（2026 年 12 月 28 日前有效）。如果无法进群，请添加「DragonDive群助手」为好友，小助手会拉你进群。

<p>
  <a href="assets/wechat-group-3.jpg"><img src="assets/wechat-group-3.jpg" height="280" alt="DragonDive 交流 3 群微信二维码" /></a>
  <a href="assets/wechat-group-2.png"><img src="assets/wechat-group-2.png" height="280" alt="DragonDive 交流 2 群微信二维码" /></a>
  <a href="assets/wechat-assistant.png"><img src="assets/wechat-assistant.png" height="280" alt="DragonDive 群助手微信二维码" /></a>
</p>

<br />

## 引用

如果 **MiniSkydive** 或 **Skydive-Arena** 对你的研究与应用有所帮助，欢迎引用我们的[论文 (arXiv:2612.35593)](https://arxiv.org/pdf/2612.35593)：

```bibtex
@article{nie2026miniskydive,
  title   = {DragonDive: Exploring Open-Source Full-Duplex Agents for Real-Time Computer Use and Interaction},
  author  = {Nie, Chang and Liu, Xiaoyu and Ji, Yuhao and Dong, Shaoqi and Du, Yuxuan and Fu, Chaoyou},
  journal = {arXiv preprint arXiv:2612.35593},
  year    = {2026},
  url     = {https://arxiv.org/pdf/2612.35593}
}
```

## 致谢

衷心感谢 **SkyDive** 在 macOS 桌面操控、原生悬浮交互设计与桌面智能体架构方面提供的优秀工作与启发。

## 贡献者

感谢每一位为 **DragonDive** 贡献代码、测试与建议的开发者！欢迎阅读 [贡献指南 (CONTRIBUTING.md)](CONTRIBUTING.md) 加入共建。

<a href="https://github.com/MiG-NJU/MiniSkydive/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=MiG-NJU/MiniSkydive" alt="DragonDive Contributors" />
</a>

## Star 趋势

<a href="https://www.star-history.com/#MiG-NJU/MiniSkydive&Date">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=MiG-NJU/MiniSkydive&type=Date&theme=dark" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=MiG-NJU/MiniSkydive&type=Date" />
   <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=MiG-NJU/MiniSkydive&type=Date" width="100%" />
 </picture>
</a>

## 开源协议

本项目基于 [Apache-2.0 License](LICENSE) 开源。
