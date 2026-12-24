# MiniSkydive fork R2 — Start here

[简体中文](fork-quickstart.zh-CN.md) · [Repository](../README.md) · [Releases](https://github.com/malonginshanghai/MiniSkydive/releases)

This is the **malonginshanghai** community fork of [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive), based on app/runtime 0.2.0. It retains the original authors, paper, license and benchmark attribution. It is not an OpenAI product.

## 1. What is new in this fork?

**R2 · local algorithmic speedups (zero extra model calls)**

- **Workflow replay cache** (`agent/workflow_cache.py`): each cleanly completed task is stored as a workflow (normalized goal, 32×18 masked screen fingerprints of start/final frames, ordered action chain). Repeating the same instruction on a visually identical screen replays the chain locally in milliseconds; the final frame is fingerprint-verified, any mismatch invalidates the entry and falls back to the normal model loop. Destructive/irreversible goals are never cached or replayed. Cache: `<runs_dir>/workflow_cache.json` (LRU 64); logs `[REPLAY] HIT … llm_calls=0`.
- **DeepSeek no-thinking fast lane** (`reasoning_effort: "none"` for actions, `minimal` for reflection), **bounded screenshot history** (`max_history_images = 3`), **deterministic multi-action bursts**, **`reflect_mode = "fast"`** and **`[SPEED]` telemetry** including `prompt_cache=<hit>/<prompt>`.
- Actual speed and model compatibility depend on the provider and workload; no fixed multiplier is promised.

**Carried over from R1**

- Up to eight labeled virtual cursors on one physical pointer; round-robin scheduling keeps click/type/Return gestures together.
- Mandarin-first local speech recognition, audio preprocessing and command-vocabulary corrections.
- SOCKS proxy support in HTTPX dependencies.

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
git switch --detach fork-v0.2.0-r2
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

For file-based configuration, edit the private, git-ignored `.env.local` with the provider's URL, model and token. Never commit or share API keys. Mandarin ASR defaults to `[asr] language = "zh"`; choose an appropriate supported language for English use. Configure `[agent] cursor_count = 1..8`, `cursor_scheduler = "round_robin"` and `[context] max_history_images = 3` in `config.toml`. To use a SOCKS proxy, the release includes HTTPX's SOCKS extra. No proxy or API changes are required for the offline demo.

On macOS, `./start_app.sh doctor` checks local dependencies and permissions; `./start_app.sh stop` stops the app/backend. `Esc` interrupts a task; `Esc` twice pauses listening. Verify permissions, endpoint/model access and billing independently. Read the source and choose only trusted providers before enabling continuous screen capture or microphone input. Screen frames and voice may be sent to the configured provider; local session history may contain sensitive material. Use harmless test data and stop before approving consequential actions.

## 5. Verification and scope

See the [release notes](https://github.com/malonginshanghai/MiniSkydive/releases) for the actual verification performed. Source distribution is distinct from signed/notarized macOS DMG and Windows/Linux/Android packages. The offline demonstration requires no account, permission, network or API key.
