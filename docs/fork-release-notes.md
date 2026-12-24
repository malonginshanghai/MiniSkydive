# MiniSkydive fork R2 · 2026-12-24

Independent community fork release, based on upstream 0.2.0. R2 is a **speed-focused** release: it keeps every R1 feature and adds local algorithmic acceleration plus a faster model loop.

## English

**New in R2 — local algorithmic speedups (fewer / zero model round-trips)**

- **Workflow replay cache** (`agent/workflow_cache.py`): every task that completes cleanly is stored as a compact workflow — normalized goal text, 32×18 masked grayscale fingerprints of the starting and finishing screens, and the ordered pointer/keyboard action chain. Repeating the same instruction on a visually identical screen replays the chain locally in milliseconds with **zero LLM calls**; the final screen is fingerprint-verified before completion, and any mismatch invalidates the entry and hands control back to the normal model loop. Destructive/irreversible goals (delete, pay, submit, close, …) are never cached or replayed. Persistent LRU (64 entries) at `<runs_dir>/workflow_cache.json`; logs `[REPLAY] HIT … llm_calls=0` / `[REPLAY] recorded …`.
- **State-aware frame reuse**: an unchanged screen (diff < 1.5%) reuses the previous frame instead of re-uploading a JPEG, preserving prompt-cache hits.
- **Streaming action execution**: actions are parsed line-by-line and queued while the model is still generating its burst.
- **Speculative early actions**: safe prep actions (`open_app` / `open_url` / overlay clear) may start from a partial transcript.
- **`[SPEED]` prompt-cache telemetry**: per-turn `ttft`, action time, wall time and `prompt_cache=<hit>/<prompt>` from provider usage.
- **Config knobs** (`[agent]`): `workflow_cache_enabled`, `workflow_cache_goal_similarity` (0.92), `workflow_cache_start_similarity` (0.93), `workflow_cache_final_similarity` (0.88).

**Carried over from R1**

- Multi-cursor collaboration: 1–8 labeled logical cursors, round-robin atomic click/type/Return gestures.
- Mandarin-first ASR configuration, microphone preprocessing and command vocabulary correction.
- DeepSeek no-thinking fast-action lane (`reasoning_effort` at top level for the official API), bounded screenshot history (`max_history_images = 3`), deterministic multi-action bursts, `reflect_mode = "fast"` and a trimmed input path.
- Fixed HTTPX SOCKS extra dependency so SOCKS-proxied environments can initialize the HTTP client.
- Bilingual quickstart, upstream-demo attribution, offline interactive demonstration and reproducible recording-executor example.

**Validation:** Python 3.12 test suite on macOS: 183 passed, 2 skipped (includes 5 workflow-replay tests: goal normalization & safety guard, cache round-trip + visual gating, zero-LLM replay on repeat, mismatch fallback + invalidation, destructive goals never recorded). The R1 offline DOM demo and recording-executor traces remain unchanged. No fixed speed multiplier is claimed: actual latency depends on the model provider, network and task; no end-to-end comparison against OpenAI Skydive was measured for this release.

**Distribution:** Source archives. Follow the [English installation guide](fork-quickstart.md) or [Chinese guide](fork-quickstart.zh-CN.md). Upstream binaries are not renamed or redistributed as fork builds. No signed/notarized fork DMG, EXE, RUN or APK is included.

## 简体中文

**R2 新增 —— 本地算法提速（更少 / 零模型往返）**

- **工作流回放缓存**（`agent/workflow_cache.py`）：每个干净完成的任务都会保存为紧凑工作流——归一化指令文本、起止画面 32×18 遮罩灰度指纹、以及有序鼠标/键盘动作链。当画面一致时重复同一指令，动作链在本地毫秒级回放，**零 LLM 调用**；完成前用终点画面指纹校验，不匹配则当场失效并交回正常模型流程。删除、支付、提交、关闭等破坏性/不可逆指令永不缓存、永不回放。持久化 LRU（64 条）位于 `<runs_dir>/workflow_cache.json`，日志输出 `[REPLAY] HIT … llm_calls=0` / `[REPLAY] recorded …`。
- **画面状态感知复用**：画面未变化（差异 < 1.5%）时复用上一帧，不重复上传 JPEG，保持 prompt-cache 命中率。
- **流式动作执行**：模型生成动作突发的同时逐行解析并交给执行器执行。
- **投机提前动作**：`open_app` / `open_url` / 清除悬浮层等安全准备动作可依据未完成语音提前触发。
- **`[SPEED]` 提示缓存可观测性**：每回合记录 `ttft`、动作耗时、墙钟时间，以及来自服务商 usage 的 `prompt_cache=<hit>/<prompt>`。
- **配置项**（`[agent]`）：`workflow_cache_enabled`、`workflow_cache_goal_similarity`（0.92）、`workflow_cache_start_similarity`（0.93）、`workflow_cache_final_similarity`（0.88）。

**R1 已有**

- **多虚拟光标**：1–8 个带标签的逻辑光标，共用真实指针；轮询调度将点击、输入、回车作为完整动作组执行。
- **普通话优先**：本地语音识别配置、麦克风音频预处理及常用指令词纠错。
- **DeepSeek 无思考快速通道**（官方 API 使用顶层 `reasoning_effort`）、历史截图上限（`max_history_images = 3`）、确定性连续动作突发、`reflect_mode = "fast"` 与精简输入路径。
- 修复 HTTPX 缺少 SOCKS 可选依赖导致代理环境初始化失败的问题。
- 双语快速安装指南、上游演示归属说明、离线中英文交互演示及可复现的记录执行器示例。

**验证范围：** macOS 上 Python 3.12 全量测试 **183 项通过、2 项跳过**（含 5 项工作流回放测试：目标归一化与安全护栏、缓存往返 + 画面门控、重复任务零 LLM 回放、不匹配回退与失效、破坏性指令永不记录）。R1 的离线 DOM 演示与记录执行器轨迹保持不变。**不承诺固定提速倍率**：实际延迟取决于模型服务、网络与任务；本版本未做与 OpenAI Skydive 的端到端对比测试。

**交付方式：** 源码压缩包。请参照[中文安装指南](fork-quickstart.zh-CN.md)或[英文指南](fork-quickstart.md)；不将上游二进制改名冒充增强分支安装包。本版不含签名、公证 DMG 或 EXE、RUN、APK。

---

# Earlier release · MiniSkydive fork R1 · 2026-12-24

**English**

- Multi-cursor collaboration: 1–8 labeled logical cursors, round-robin atomic click/type/Return gestures.
- Mandarin-first ASR configuration, microphone preprocessing and command vocabulary correction.
- DeepSeek fast-action lane, bounded screenshot history, deterministic action bursts and conditional fast verification.
- Fixed HTTPX SOCKS extra dependency so SOCKS-proxied environments can initialize the HTTP client.
- Bilingual quickstart, upstream-demo attribution, offline interactive demonstration and reproducible recording-executor example.

**Validation (R1):** Python 3.12 Linux suite: 177 passed, 3 skipped. Both English and Chinese offline traces completed nine recorded actions (one executor action at a time); DOM playback, pause, reset and language switching passed. No live LLM, microphone, desktop automation or native installer was tested for this release. No end-to-end latency claim.

**简体中文**

- 1–8 个虚拟光标协作，共用真实指针；轮询调度完整执行点击、输入、回车。
- 普通话优先识别、音频预处理及常用指令词纠错。
- DeepSeek 快速动作通道、历史截图窗口、确定性连续动作及条件快速验证。
- 修复 HTTPX 缺少 SOCKS 可选依赖导致代理环境初始化失败的问题。
- 新增双语快速安装指南、上游演示归属说明、离线中英文交互演示及可复现的记录执行器示例。

**验证范围（R1）：** Python 3.12 Linux 全量测试 177 项通过、3 项跳过；中英文离线样例均完成 9 个记录动作（单执行器串行），DOM 回放、暂停、重置和语言切换通过。未调用真实大模型、麦克风或操控真实桌面；未验证原生安装包及端到端延迟。

---

Upstream: [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive), [Apache-2.0](../LICENSE). This is not an official OpenAI product.
