# DragonDive R3 · 2026-12-26

Independent community fork release, based on upstream MiG-NJU/MiniSkydive 0.2.0. R3 is an **accuracy, grounding and multi-task** release and the first published under the **DragonDive** name. It keeps all earlier R1/R2 capabilities (local algorithmic speedups, multi-cursor collaboration, Mandarin ASR and personal-name lexicon, token-saving request gates).

## English

**New in R3 — DragonDive rename and desktop accuracy upgrade**

- **Rename to DragonDive**: macOS/Windows/Linux/Android app bundles, UI strings, launch/packaging scripts, assets and docs are renamed from MiniSkydive to DragonDive. The internal Python package (`skydive_agent`), CLI (`skydive-agent`) and config keys are unchanged so existing installations and `.env.local` files keep working. Upstream attribution, license and paper references are preserved.
- **Structured screen evidence (`agent/desktop_observation.py`, `DragonDiveKit/Capture/DesktopObservation.swift`)**: the native macOS client collects Accessibility controls and supplements sparse regions with Apple Vision OCR. The planner can emit named clicks (`click X Y target="exact label"`), `activate "exact label"` and `expect_ui="..."` to verify the expected UI appeared.
- **One action at a time (`verify_each_action = true` by default, `agent/screen_steps.py`)**: after each desktop action the client re-grounds on a fresh screenshot before planning the next one. Named clicks are validated against the current app, process, window and hit-tested control; stale targets are rejected, and repeated/failed actions are caught locally. `verify_each_action = false` restores the faster multi-action burst mode.
- **Local intent guards (`agent/intent.py`)**: standalone stop commands abort locally; unambiguous read-only questions stay answer-only (action output is discarded); ambiguous requests get a short clarification; exact single-step “open / switch to app” commands are handled by deterministic local launch (`agent/local_launch.py`) and verified from the active app identifier.
- **macOS near-speech microphone gate (`NearSpeechGate.swift`)**: off / light / near / strict presets (default near), 20 ms RMS gating with onset protection; Mandarin VAD adds 160 ms pre-roll and 620 ms hangover with live partial captions.
- **Task center with per-cursor jobs (`api/cursor_tasks.py`)**: assign independent goals to M1–M8 in parallel, stop each task separately, show per-task phase/step/time and progress in the floating bar; local rules split phrases like “分别计算 12×5 和 30÷2” or “M1：打开日历；M2：打开计算器” across idle cursors.
- **Built-in local Mahjong !! pair finder (`agent/tile_board.py`, `agent/tile_player.py`)**: recognizes supported boards locally (layered geometry + rim detection) and plays pairs via the existing cursor/click controllers with verification; no model calls during pairing.
- **Accuracy-first defaults** (`config.toml`): 32K context, `max_history_images = 2`, JPEG quality 75, screen watch only after an explicit monitoring request, no speculative partial-speech dispatch, workflow replay preserved but disabled by default (`workflow_cache_enabled = false`), `fast_burst_max_steps = 6`, `slow_max_tool_rounds = 3`.
- **Included since R2** (committed after the R2 tag): personal-name ASR lexicon with pinyin fuzzy repair and spoken clarification learning (`桑总`/`张总`), token-saving speculative/watch gates, and `[USAGE]` per-task usage telemetry.
- Detailed rules and thresholds (Chinese): [`docs/desktop-accuracy.zh-CN.md`](desktop-accuracy.zh-CN.md).

**Validation (2026-12-26, macOS Apple Silicon):**

- Python 3.12 full suite: **308 passed, 2 skipped** — includes 44 desktop-accuracy tests, 32 local Mahjong player tests, 5 per-cursor task tests, plus existing speed/replay/ASR/multi-cursor suites.
- Swift package (`swift test`): **22 tests in 2 suites passed** (clean-room kit tests including named actions, icon targeting, near-speech filtering and Vision OCR).
- Local native bundle `app/build/DragonDive.app` (`ai.dragondive.app`, version 0.2.0) builds from source. Go launcher tests were not run in this environment (Go not installed).

**Distribution:** source archive. No signed/notarized DMG, EXE, APK or other prebuilt binary is attached. Configure your own API endpoint/model/token; no key is included.

## 简体中文

**R3 新增 —— 更名 DragonDive 与桌面准确度升级**

- **更名为 DragonDive**：macOS / Windows / Linux / Android 应用包、界面文案、启动与打包脚本、素材和文档统一更名；内部 Python 包（`skydive_agent`）、命令行（`skydive-agent`）和配置键保持不变，已有安装与 `.env.local` 可直接沿用。上游署名、开源许可与论文引用完整保留。
- **结构化屏幕证据**（`agent/desktop_observation.py`、`DragonDiveKit/Capture/DesktopObservation.swift`）：macOS 原生端采集辅助功能（AX）控件，控件稀疏区域用 Apple Vision OCR 补充。规划器可输出具名点击 `click X Y target="..."`、`activate "完整名称"` 以及 `expect_ui="..."` 校验预期界面是否出现。
- **一次一个桌面动作**（默认 `verify_each_action = true`，`agent/screen_steps.py`）：每个桌面操作后先用新截图重新定位再规划下一步；具名点击校验当前应用、进程、窗口与命中控件，过期目标被拦截，重复/失败操作本机识别。设为 `false` 可恢复更快的连续多动作突发模式。
- **本地意图护栏**（`agent/intent.py`）：独立停止指令本地中止；明确只读问题保持只回答（丢弃动作输出）；歧义请求先短问澄清；明确的单步“打开 / 切换应用”由本地确定性启动（`agent/local_launch.py`）并核对前台应用标识。
- **macOS 近讲麦克风过滤**（`NearSpeechGate.swift`）：关闭 / 轻度 / 近讲 / 严格（默认近讲），20 ms RMS 门控并保护句首；普通话 VAD 增加 160 ms 首音预留与 620 ms 停顿，实时字幕保留。
- **任务中心 + 每鼠标独立任务**（`api/cursor_tasks.py`）：可给 M1–M8 并行分配独立目标、逐任务停止，悬浮栏显示各任务阶段/步骤/用时与进度；本地规则可将“分别计算 12×5 和 30÷2”“M1：打开日历；M2：打开计算器”等拆分给空闲鼠标。
- **内置本地 Mahjong !! 配对执行器**（`agent/tile_board.py`、`agent/tile_player.py`）：本机识别支持的牌局（分层几何 + 亮边检测），通过现有光标/点击控制器执行并校验，配对过程零模型调用。
- **准确度优先默认值**（`config.toml`）：32K 上下文、`max_history_images = 2`、JPEG 质量 75、屏幕监听仅在明确请求后启用、不做半句提前动作、工作流回放保留但默认关闭（`workflow_cache_enabled = false`）、`fast_burst_max_steps = 6`、`slow_max_tool_rounds = 3`。
- **R2 标签后新增并包含在本版**：个人姓名同音词典 + 拼音模糊纠错 + 口头澄清学习（`桑总`/`张总`）、省 token 的推测/监听门控、`[USAGE]` 每任务用量日志。
- 详细规则与阈值见 [`docs/desktop-accuracy.zh-CN.md`](desktop-accuracy.zh-CN.md)。

**验证范围（2026-12-26，macOS Apple Silicon）：**

- Python 3.12 全量测试：**308 项通过、2 项跳过**——含 44 项桌面准确度测试、32 项本地 Mahjong 执行器测试、5 项每鼠标独立任务测试，以及既有提速/回放/ASR/多光标测试。
- Swift 包（`swift test`）：**2 个测试套件共 22 项通过**（含具名动作、图标定位、近讲过滤与 Vision OCR）。
- 本机可从源码构建 `app/build/DragonDive.app`（`ai.dragondive.app`，版本 0.2.0）。本环境未安装 Go，未运行 Go 启动器测试。

**交付方式：** 源码压缩包。本版不附带已签名/公证的 DMG、EXE、APK 等预编译安装包；不包含任何 API Key，请自行配置模型服务。

---

# Earlier release · DragonDive fork R2 · 2026-12-24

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

# Earlier release · DragonDive fork R1 · 2026-12-24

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
