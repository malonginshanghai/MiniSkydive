# DragonDive R3 — Start here

[简体中文](fork-quickstart.zh-CN.md) · [Repository](../README.md) · [Releases](https://github.com/malonginshanghai/MiniSkydive/releases)

This is the **malonginshanghai** community fork of [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive), based on app/runtime 0.2.0. It retains the original authors, paper, license and benchmark attribution. It is not an OpenAI product.

## 1. What is new in this fork?

**R3 · DragonDive — desktop accuracy, grounding and multi-task upgrade**

- **Renamed to DragonDive** across the macOS/Windows/Linux/Android apps, UI, launch scripts and docs; the internal Python package remains `skydive_agent` and the CLI remains `skydive-agent` for compatibility.
- **Structured screen evidence**: the native macOS client collects Accessibility controls and supplements them with Apple Vision OCR. The planner can target named controls (`click X Y target="..."`), call `activate "exact label"` and attach `expect_ui="..."` to verify that the expected UI appeared.
- **One action at a time** (`verify_each_action = true` by default): after each desktop action, re-ground on a fresh screenshot before the next one. Named clicks are validated against the current window and local hit-testing, stale targets are rejected, and repeated/failed actions are caught locally.
- **Local guards and deterministic launch**: stop commands abort locally; unambiguous read-only questions stay answer-only; ambiguous requests get a short clarification; exact single-step “open/switch to app” requests are verified locally without a model round-trip.
- **macOS near-speech microphone gate** (off / light / near / strict, default near) plus Mandarin VAD pre-roll (160 ms) and hangover (620 ms).
- **Task center with per-cursor jobs**: assign independent goals to M1–M8 in parallel, stop each task separately, and see per-task progress in the floating bar. The bundled **local Mahjong !! pair finder** plays supported boards with local vision and mouse clicks (no model calls while pairing).
- **Accuracy-first defaults**: 32K context, `max_history_images = 2`, JPEG quality 75, screen watch only after an explicit monitoring request, no speculative partial-speech actions, and workflow replay disabled by default (`workflow_cache_enabled = false`; existing entries are preserved).
- See [Desktop accuracy notes (Chinese)](desktop-accuracy.zh-CN.md) for the detailed rules and thresholds.
- Earlier releases still included: 1–8 virtual cursors, Mandarin ASR + personal-name lexicon (`桑总`/`张总` homophone repair), token-saving request gates, workflow replay cache (optional), DeepSeek no-thinking fast lane, bounded screenshot history, multi-action bursts and `[SPEED]`/`[USAGE]` telemetry. Actual speed and model compatibility depend on the provider and workload; no fixed multiplier is promised.

## 2. Watch or try the demo

- [Original upstream English video](https://youtu.be/8TUHeB0NAtU) · [Original upstream Chinese video](https://youtu.be/d3icdHYXgNI). These videos document the upstream project, not a recording of this fork release.
- **Fork-specific offline playback:** download the release source ZIP, extract it, and open [fork-demo.html](fork-demo.html) in a desktop browser. Toggle English / 简体中文, Play, Pause, Next action, or Reset. The trace was produced by the actual parser and cursor scheduler with a recording executor; it does not control your desktop or measure latency.
- To reproduce the trace from source, after installing the project:
  ```bash
  python examples/demo_cursors.py --lang en
  python examples/demo_cursors.py --lang zh
  ```
  In a source checkout created by the installer, use `.venv/bin/python` (Windows: `.venv\Scripts\python.exe`) instead of `python`.
- For live experimentation on your own machine, use a **disposable, blank** local document or a synthetic spreadsheet. Example prompts: “Let three cursors fill the three column headers Name, Qty, Status.” and “Stop.” The system has a single physical pointer: virtual cursors are coordinated, not three independent physical mice. Outcomes depend on the configured provider and platform.

## 3. Install the fork from source

### macOS (recommended: 14+, Apple Silicon or Intel)

Prerequisites: Git, Xcode Command Line Tools, Python 3.11+ (or uv), Internet for dependency/model downloads, and an authorized model API account.

```bash
xcode-select --install   # only if Command Line Tools is missing
git clone https://github.com/malonginshanghai/MiniSkydive.git
cd MiniSkydive
git switch --detach fork-v0.2.0-r3
./install.sh
cp .env.example .env.local   # first setup only; don't overwrite an existing configuration
./start_app.sh
```

Alternatively extract this release's source ZIP and run the same install commands without the git clone/switch. The first command may require you to wait for the OS installer; finish it before continuing. In System Settings → Privacy & Security, grant microphone, Accessibility and Screen Recording only if you intend to use those capabilities. Enter the provider configuration in Settings → API & Model. No key is supplied.

### Windows and Linux (preview)

Use this fork's source checkout, at its release tag, as above.

- Windows 10/11 x64: run `windows\install_windows.bat`, then `windows\start_windows.bat`. [Platform guide](windows.md).
- Linux x86_64: run `./linux/install_linux.sh`, then `./linux/start_linux.sh`. [Platform guide and OS dependencies](linux.md).
- Android 11+ / ADB: see [phone guide](phone.md). The standalone APK linked in the original guide is **upstream**, not a fork binary. Native mobile-specific behavior is not validated in this fork release.
- MCP / Skill: see [plugin/skydive-computer-use](../plugin/skydive-computer-use).

Native installers from the original project are available at [upstream releases](https://github.com/MiG-NJU/MiniSkydive/releases), but do **not** include this fork's enhancements unless the upstream project merges them. Do not mix the two builds.

## 4. Configure and check

In Settings → API & Model (or the floating-bar gear on other desktop systems) choose the protocol and your authorized endpoint, model and API token. HTTP VLM models must accept images; OpenAI Realtime and Gemini Live have separate WebSocket settings. API services and models may cost money; local ASR does not replace the model API.

For file-based configuration, edit the private, git-ignored `.env.local` with the provider's URL, model and token. Never commit or share API keys. Mandarin ASR defaults to `[asr] language = "zh"`; choose an appropriate supported language for English use. Configure `[agent] cursor_count = 1..8`, `cursor_scheduler = "round_robin"` and `[context] max_history_images = 2` in `config.toml`. To use a SOCKS proxy, the release includes HTTPX's SOCKS extra. No proxy or API changes are required for the offline demo.

On macOS, `./start_app.sh doctor` checks local dependencies and permissions; `./start_app.sh stop` stops the app/backend. `Esc` interrupts a task; `Esc` twice pauses listening. Verify permissions, endpoint/model access and billing independently. Read the source and choose only trusted providers before enabling continuous screen capture or microphone input. Screen frames and voice may be sent to the configured provider; local session history may contain sensitive material. Use harmless test data and stop before approving consequential actions.

## 5. Verification and scope

See the [release notes](https://github.com/malonginshanghai/MiniSkydive/releases) for the actual verification performed. Source distribution is distinct from signed/notarized macOS DMG and Windows/Linux/Android packages. The offline demonstration requires no account, permission, network or API key.
