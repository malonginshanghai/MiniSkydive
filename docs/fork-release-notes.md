# MiniSkydive fork R1 · 2026-12-24

Independent community fork release, based on upstream 0.2.0.

## English

- Multi-cursor collaboration: 1–8 labeled logical cursors, round-robin atomic click/type/Return gestures.
- Mandarin-first ASR configuration, microphone preprocessing and command vocabulary correction.
- DeepSeek fast-action lane, bounded screenshot history, deterministic action bursts and conditional fast verification.
- Fixed HTTPX SOCKS extra dependency so SOCKS-proxied environments can initialize the HTTP client.
- Bilingual quickstart, upstream-demo attribution, offline interactive demonstration and reproducible recording-executor example.

**Validation:** Python 3.12 Linux suite: 177 passed, 3 skipped. Both English and Chinese offline traces completed nine recorded actions (one executor action at a time); DOM playback, pause, reset and language switching passed. No live LLM, microphone, desktop automation or native installer was tested for this release. No end-to-end latency claim.

**Distribution:** Source archives. Follow the [English installation guide](fork-quickstart.md) or [Chinese guide](fork-quickstart.zh-CN.md). Upstream binaries are not renamed or redistributed as fork builds. No signed/notarized fork DMG, EXE, RUN or APK is included.

## 简体中文

- 1–8 个虚拟光标协作，共用真实指针；轮询调度完整执行点击、输入、回车。
- 普通话优先识别、音频预处理及常用指令词纠错。
- DeepSeek 快速动作通道、历史截图窗口、确定性连续动作及条件快速验证。
- 修复 HTTPX 缺少 SOCKS 可选依赖导致代理环境初始化失败的问题。
- 新增双语快速安装指南、上游演示归属说明、离线中英文交互演示及可复现的记录执行器示例。

**验证范围：** Python 3.12 Linux 全量测试 177 项通过、3 项跳过；中英文离线样例均完成 9 个记录动作（单执行器串行），DOM 回放、暂停、重置和语言切换通过。未调用真实大模型、麦克风或操控真实桌面；未验证原生安装包及端到端延迟。

**交付方式：** 源码压缩包。请参照[中文安装指南](fork-quickstart.zh-CN.md)或[英文指南](fork-quickstart.md)；不将上游二进制改名冒充增强分支安装包。本版不含签名、公证 DMG 或 EXE、RUN、APK。

Upstream: [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive), [Apache-2.0](../LICENSE). This is not an official OpenAI product.
