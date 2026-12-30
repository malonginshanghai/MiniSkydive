"""DragonDive Protocol v1 WebSocket bridge (`/v1/session`) for DragonDive.app.

Connects the native macOS Swift App shell (ScreenCaptureKit + MicStreamer + native
Quartz/AX Executor + floating Buddy/HUD overlay) directly to `SkyDiveRuntime`:
  - Incoming 24 kHz PCM16 audio -> local Silero ONNX VAD -> OpenAI-compatible Qwen3-ASR-1.7B HTTP
  - Incoming JPEG screen frames -> live memory + timestamped `history.txt` / `frames/`
  - Outgoing fast no-CoT actions -> translated from 0..1000 grid to frame pixels and
    dispatched immediately line-by-line via `computer.commands` to the macOS App
  - Post-action low-thinking JSON reflection -> shared 32K KV-cache multi-turn history
"""
from __future__ import annotations

import asyncio
import copy
import json
import math
import re
import struct
import sys
import time
import uuid
from dataclasses import replace
from io import BytesIO
from typing import Any

import numpy as np
from PIL import Image
from starlette.websockets import WebSocket, WebSocketDisconnect

from .cursor_tasks import CursorTasks, assignments, progress
from ..agent.tile_player import MAHJONG_APP, tile_hint, tile_limit, tile_resume, tile_voice
from ..actions.esc_monitor import GlobalEscMonitor
from ..actions.executor import (
    ActionExecutor,
    MacOSExecutor,
    _catmull_rom_smooth,
    capture_macos_screen,
    capture_platform_screen,
    make_platform_executor,
    normalize_device_target,
)
from ..actions.multi_cursor import CoordinatedExecutor
from ..actions.parser import match_instant_clear, match_instant_partial_prep
from ..agent.runtime import SkyDiveRuntime, _OVERLAY_VERBS
from ..agent.screen_steps import input_guard
from ..agent.desktop_observation import parse_regions
from ..agent.intent import active_direction, answer_only, is_stop_request, voice_clarification
from ..audio.asr import transcribe_for_session
from ..audio.asr_correction import correct_asr_text
from ..audio.asr_lexicon import get_lexicon
from ..context.history_store import HistoryStore
from ..llm.realtime_bridge import RealtimeSessionBridge, resolve_realtime_provider
from ..types import ActionCommand, ActionResult, EngineEvent, ScreenFrame

MEDIA_HEADER = struct.Struct(">BdI")
MODES = {"dry-run", "background", "drive"}
_VOICE_FILLERS = {
    "我", "你", "他", "这个", "然后", "那个", "就是", "嗯", "啊", "呃", "哦", "唉", "喂", "うん", "ん", "あ",
    "uh", "um", "hm", "hmm", "ah", "oh", "okay", "ok", "yeah", "yep", "yes", "no", "can", "too", "p", "a", "i",
}
_INCOMPLETE_PARTIAL_PREFIXES = {
    "你好", "你好帮", "你好帮我", "你好帮我把", "你好请", "你好请帮我",
    "帮我", "帮我把", "帮我看", "帮我看看", "请帮我", "请帮我把", "请问", "我说的是", "我说", "我想", "那个", "就是",
}
_CJK_OR_LATIN_RE = re.compile(r"[A-Za-z0-9\u4e00-\u9fff]")


def _is_voice_filler(text: str) -> bool:
    cleaned = text.strip().strip("。，！？,.!?…~～、 ")
    if not cleaned or re.fullmatch(r"[嗯啊呃哦唉]+", cleaned):
        return True
    if cleaned.lower() in _VOICE_FILLERS:
        return True
    # Filter short non-CJK/non-Latin background-music ASR hallucinations (e.g., stray Devanagari/Thai/Arabic)
    if len(cleaned) <= 18 and not _CJK_OR_LATIN_RE.search(cleaned):
        return True
    return False


def _is_incomplete_partial_prefix(text: str) -> bool:
    """Filter bare greetings/lead-ins during mid-speech partial ASR so they don't waste LLM calls."""
    compact = re.sub(r"[\s。，！？,.!?…~～、]+", "", text or "")
    return compact in _INCOMPLETE_PARTIAL_PREFIXES


# Actionable-intent cues for speculative partial-speech LLM calls (token gate).
# A mid-sentence fragment is only worth an extra full-context model round-trip when it
# already carries a command verb, not when it is chatter, a question, or an ASR stub.
_EARLY_ACTION_CUE_RE = re.compile(
    r"打开|开一下|新建|创建|插入|添加|增加|点击|点一下|点开|双击|输入|填写|填入|填上|填|录入|粘贴|复制|"
    r"保存|关闭|退出|删除|清空|搜索|查找|查一下|查看|看一下|找一下|滚动|滑动|拖动|拖到|选择|选中|勾选|"
    r"切换|播放|暂停|停止|继续|放大|缩小|截图|截屏|标注|圈出|圈一下|发送|提交|上传|下载|安装|启动|运行|"
    r"设置|调整|整理|排序|筛选|求和|计算|算一下|相加|相乘|统计|汇总|重命名|替换|刷新|登录|访问|写一下|写上|"
    r"改成|修改|"
    r"open|click|type|press|save|close|search|scroll|drag|select|copy|paste|delete|create|fill|enter|submit|"
    r"play|pause|stop|start|switch|zoom|sort|filter|sum|calculate|insert|write|find",
    re.I,
)


def _is_actionable_partial_for_speculation(text: str) -> bool:
    """True when a partial utterance already contains an actionable command cue."""
    return bool(_EARLY_ACTION_CUE_RE.search(text or ""))


def _should_speculate_partial(
    cfg_a: Any,
    partial: str,
    *,
    cleaned_len: int,
    attempt_count: int,
    last_partial_len: int,
    acted_count: int,
) -> bool:
    """Token gate for speculative mid-speech LLM calls.

    Skipping a fragment costs nothing in accuracy: the finalized utterance is still processed
    normally once speech ends. It only avoids paying an extra full-context model round-trip
    for chatter/questions/short ASR stubs that almost always ended as `noop`.
    """
    if not getattr(cfg_a, "early_action_on_partial", True):
        return False
    if _is_incomplete_partial_prefix(partial):
        return False
    if getattr(cfg_a, "early_action_cue_gate", True) and not _is_actionable_partial_for_speculation(partial):
        return False
    min_chars = max(cfg_a.early_action_min_chars, 5 if attempt_count == 0 else cfg_a.early_action_min_chars)
    if cleaned_len < min_chars:
        return False
    if acted_count >= cfg_a.early_action_max_per_utterance:
        return False
    if attempt_count != 0 and (cleaned_len - last_partial_len) < 4:
        return False
    return True


def resample_pcm16(pcm: bytes, src_rate: int, dst_rate: int) -> bytes:
    """Fast linear PCM16 mono resampler (e.g. 24 kHz App mic -> 16 kHz Silero VAD)."""
    if src_rate == dst_rate or len(pcm) < 4:
        return pcm
    samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    n_src = samples.shape[0]
    n_dst = max(1, int(round(n_src * dst_rate / float(src_rate))))
    x_old = np.linspace(0.0, 1.0, num=n_src, endpoint=False)
    x_new = np.linspace(0.0, 1.0, num=n_dst, endpoint=False)
    out = np.interp(x_new, x_old, samples)
    return np.clip(np.round(out), -32768, 32767).astype(np.int16).tobytes()


def _frame_size(frame: ScreenFrame | None) -> tuple[int, int]:
    return (
        frame.width if frame and frame.width > 0 else 1470,
        frame.height if frame and frame.height > 0 else 956,
    )


def _pixel(value: float, size: int, coord_space: str) -> int:
    px = value if coord_space == "pixel" else value / 1000.0 * (size - 1)
    return max(0, min(size - 1, round(px)))


def _ink_payload(
    cmd: ActionCommand,
    frame: ScreenFrame | None,
    coord_space: str,
    model_frame: ScreenFrame | None = None,
) -> dict[str, Any]:
    """Send both screenshot pixels and unit coordinates for clients without a capture mapping."""
    shape, args = cmd.verb.lower(), cmd.args
    params: dict[str, Any] = {}
    payload: dict[str, Any] = {"shape": shape, "params": params}
    if "color" in args:
        payload["color"] = args["color"]
    if "ttl" in args:
        payload["ttl_ms"] = int(args["ttl"])
    if shape in ("caption", "label"):
        params["text"] = args["text"]
    if shape in ("clear", "caption"):
        return payload

    w, h = _frame_size(frame)
    src_w = model_frame.width if model_frame and model_frame.width > 0 else w
    src_h = model_frame.height if model_frame and model_frame.height > 0 else h
    params.update(frame_w=w, frame_h=h)

    def _scaled_px(value: float, size: int, src_size: int) -> int:
        if coord_space == "pixel" and src_size != size:
            return _pixel(float(value) * (size / float(src_size)), size, "pixel")
        return _pixel(float(value), size, coord_space)

    def norm(value: float, src_size: int) -> float:
        return min(1.0, max(0.0, float(value) / (src_size if coord_space == "pixel" else 1000.0)))

    if shape == "label":
        x, y = args["x"], args["y"]
        params.update(
            x=_scaled_px(x, w, src_w),
            y=_scaled_px(y, h, src_h),
            nx=norm(x, src_w),
            ny=norm(y, src_h),
            bg=args.get("bg", True),
        )
    else:
        params["points"] = [[_scaled_px(x, w, src_w), _scaled_px(y, h, src_h)] for x, y in args["points"]]
        params["norm_points"] = [[norm(x, src_w), norm(y, src_h)] for x, y in args["points"]]
        if "width" in args:
            params["width"] = args["width"]
    return payload


def translate_command_to_skydive(
    cmd: ActionCommand,
    frame: ScreenFrame | None,
    *,
    display_id: int = 0,
    coord_space: str = "normalized",
    model_frame: ScreenFrame | None = None,
) -> tuple[str | None, dict[str, Any] | None]:
    """Translate an ActionCommand into DragonDive Swift CommandParser grammar.

    Returns `(wire_line, target_dict)`. `wire_line` is `None` for verbs that should be
    handled locally on the brain side (e.g. `open_app`, `noop`).
    """
    verb = cmd.verb.lower()
    args = cmd.args
    w, h = _frame_size(frame)
    src_w = model_frame.width if model_frame and model_frame.width > 0 else w
    src_h = model_frame.height if model_frame and model_frame.height > 0 else h

    def _px(nx: Any, ny: Any) -> tuple[int, int]:
        if coord_space == "pixel":
            sx = float(nx) * (w / float(src_w)) if src_w != w else float(nx)
            sy = float(ny) * (h / float(src_h)) if src_h != h else float(ny)
            return max(0, min(w - 1, int(round(sx)))), max(0, min(h - 1, int(round(sy))))
        return _pixel(float(nx), w, coord_space), _pixel(float(ny), h, coord_space)

    if verb in _OVERLAY_VERBS:
        parts = [verb]
        if verb in ("pen", "marker"):
            parts.extend(f"{x} {y}" for x, y in (_px(*point) for point in args["points"]))
        if verb == "label":
            x, y = _px(args["x"], args["y"])
            parts.append(f"{x} {y}")
        if verb in ("caption", "label"):
            parts.append(json.dumps(args["text"], ensure_ascii=False))
        if "color" in args:
            parts.append(f"color={args['color']}")
        if "width" in args:
            parts.append(f"width={args['width']:g}")
        if verb == "label":
            parts.append("bg=on" if args.get("bg", True) else "bg=off")
        if "ttl" in args:
            parts.append(f"ttl={args['ttl']}")
        return " ".join(parts), None

    if verb == "move":
        px, py = _px(args["x"], args["y"])
        return f"move {px} {py}", {"x": px, "y": py, "display": display_id}
    if verb == "click":
        px, py = _px(args["x"], args["y"])
        btn = str(args.get("button", "left")).lower()
        line = f"click {px} {py}" if btn == "left" else f"click {px} {py} {btn}"
        return line, {"x": px, "y": py, "display": display_id}
    if verb == "double_click":
        px, py = _px(args["x"], args["y"])
        return f"double {px} {py}", {"x": px, "y": py, "display": display_id}
    if verb == "right_click":
        px, py = _px(args["x"], args["y"])
        return f"click {px} {py} right", {"x": px, "y": py, "display": display_id}
    if verb == "drag":
        x1, y1 = _px(args["x1"], args["y1"])
        x2, y2 = _px(args["x2"], args["y2"])
        return f"drag {x1} {y1} {x2} {y2}", {"x": x1, "y": y1, "display": display_id}
    if verb == "scroll":
        px, py = _px(args["x"], args["y"])
        dx = int(args.get("dx", 0))
        dy = int(args.get("dy", 0))
        return f"scroll {px} {py} {dx} {dy}", {"x": px, "y": py, "display": display_id}
    if verb == "type":
        text = str(args.get("text", ""))
        if not text:
            return None, None
        return f"type {json.dumps(text, ensure_ascii=False)}", None
    if verb in ("press", "hotkey"):
        keys = [str(k).strip().lower() for k in args.get("keys", []) if str(k).strip()]
        if not keys:
            return None, None
        return f"press {'+'.join(keys)}", None
    if verb == "wait":
        ms = max(0, min(10_000, int(args.get("ms", 200))))
        return f"wait {ms}", None
    if verb == "done":
        text = str(args.get("text", ""))
        return f"done {json.dumps(text, ensure_ascii=False)}", None
    if verb in ("open_app", "open_url", "say", "noop", "escalate"):
        return None, None
    return None, None


def _build_ink_stroke(
    cmd: ActionCommand,
    frame: ScreenFrame | None,
    coord_space: str,
    model_frame: ScreenFrame | None = None,
) -> tuple[list[list[float]], str, int, int]:
    """Build smoothed pixel-space polyline points and semantic brush color for live desktop overlay ink."""
    fw = frame.width if frame and frame.width > 0 else 1470
    fh = frame.height if frame and frame.height > 0 else 956
    src_w = model_frame.width if model_frame and model_frame.width > 0 else fw
    src_h = model_frame.height if model_frame and model_frame.height > 0 else fh

    def _to_px(x: float, y: float) -> tuple[float, float]:
        if coord_space == "pixel":
            sx = float(x) * (fw / float(src_w)) if src_w != fw else float(x)
            sy = float(y) * (fh / float(src_h)) if src_h != fh else float(y)
            return (max(0.0, min(float(fw), sx)), max(0.0, min(float(fh), sy)))
        return (
            max(0.0, min(1000.0, float(x))) / 1000.0 * fw,
            max(0.0, min(1000.0, float(y))) / 1000.0 * fh,
        )

    v = cmd.verb.lower()
    a = cmd.args
    if v == "circle":
        cx, cy = _to_px(float(a["cx"]), float(a["cy"]))
        rx_pt, _ = _to_px(float(a["cx"]) + float(a["r"]), float(a["cy"]))
        r = max(2.0, abs(rx_pt - cx))
        segs = max(16, min(72, int(a.get("segments", 36))))
        pts = [[round(cx + r * math.cos(2.0 * math.pi * i / segs), 1), round(cy + r * math.sin(2.0 * math.pi * i / segs), 1)] for i in range(segs + 1)]
        return pts, "gold", fw, fh

    if v == "ellipse":
        cx, cy = _to_px(float(a["cx"]), float(a["cy"]))
        rx_pt, _ = _to_px(float(a["cx"]) + float(a["rx"]), float(a["cy"]))
        _, ry_pt = _to_px(float(a["cx"]), float(a["cy"]) + float(a["ry"]))
        rx, ry = max(2.0, abs(rx_pt - cx)), max(2.0, abs(ry_pt - cy))
        rad = math.radians(float(a.get("angle", 0.0)))
        ca, sa = math.cos(rad), math.sin(rad)
        segs = max(16, min(72, int(a.get("segments", 36))))
        pts = []
        for i in range(segs + 1):
            th = 2.0 * math.pi * i / segs
            lx, ly = rx * math.cos(th), ry * math.sin(th)
            pts.append([round(cx + lx * ca - ly * sa, 1), round(cy + lx * sa + ly * ca, 1)])
        # Lower-canvas small angled ellipses (e.g. leaves along a stem) render in emerald; petals in rose
        col = "emerald" if (cy > fh * 0.56 and max(rx, ry) < min(fw, fh) * 0.11) else "rose"
        return pts, col, fw, fh

    if v == "stroke":
        raw_pts = [_to_px(float(p[0]), float(p[1])) for p in (a.get("points") or []) if len(p) >= 2]
        smooth = _catmull_rom_smooth(raw_pts)
        pts = [[round(px, 1), round(py, 1)] for px, py in smooth]
        if len(raw_pts) >= 2:
            dx = abs(raw_pts[-1][0] - raw_pts[0][0])
            dy = raw_pts[-1][1] - raw_pts[0][1]
            col = "emerald" if dy > max(40.0, dx * 1.1) else "sky"
        else:
            col = "sky"
        return pts, col, fw, fh

    return [], "sky", fw, fh


class _SkydiveWireExecutor:
    """ActionExecutor bridging `SkyDiveRuntime` fast-action stream -> `Skydive-Agent.app`."""

    def __init__(self, session: "SkydiveAppSession") -> None:
        self._session = session
        self._local_macos = MacOSExecutor(coord_space=session.base_runtime.cfg.agent.coord_space)
        self._alt_executors: dict[tuple[str, str], ActionExecutor] = {}

    @property
    def emits_cursor_position(self) -> bool:
        # The generic preview assumes a 10000-unit canvas. Native positions
        # are sent once below in the actual screenshot coordinate space.
        return self._session.latest_app_frame is not None and "virtual_cursor" in self._session.client_capabilities

    def _cursor_meta(self, cmd: ActionCommand) -> dict[str, Any]:
        arb = self._session.runtime.cursor_arbiter
        # The arbiter already selected the physical gesture owner before dispatch.
        cid = cmd.args.get("cursor_id", arb._active_cursor_id)
        cur = arb.cursor_for(cid)
        return {"cursor_id": cur.cursor_id, "label": cur.label, "color": cur.color_css}

    def _local_executor(self) -> ActionExecutor:
        target = self._session._resolved_target()
        if target == "macos":
            return self._local_macos
        cfg_a = self._session.runtime.cfg.agent
        key = (target, cfg_a.adb_serial)
        ex = self._alt_executors.get(key)
        if ex is None:
            ex = make_platform_executor(
                target=target,
                dry_run=False,
                coord_space=cfg_a.coord_space,
                adb_serial=cfg_a.adb_serial,
                adb_path=cfg_a.adb_path,
            )
            self._alt_executors[key] = ex
        return ex

    async def _preflight(self, cmd: ActionCommand, frame: ScreenFrame | None) -> str | None:
        # Run here, after any cursor arbitration. Never use an old planning frame
        # as permission to click the new contents of a window.
        s = self._session
        if not frame or not frame.front_window or not s.latest_app_frame:
            return "missing_focus_frame"
        current = s.latest_app_frame
        # Prefer the live feed. A static desktop may stop streaming, in which
        # case one local pull suffices. Neither path sends a frame to the LLM.
        if current.ts < frame.ts or time.time() - current.ts > .35 or not current.front_window:
            start = time.time()
            options = {"inspect_front": True} if cmd.args.get("field_token") else {}
            current = await s._capture_fresh_frame(s.latest_app_seq + 1, inspect_controls=False, **options)
            if current is None or current.ts < start or not current.front_window:
                return "missing_focus_frame"
        if max(current.width, current.height) > max(frame.width, frame.height):
            current = await asyncio.to_thread(SkyDiveRuntime._downscale_frame, current, max(frame.width, frame.height))
        return await asyncio.to_thread(input_guard, frame, current, cmd, s.runtime.cfg.agent.coord_space)

    async def execute_overlay(self, cmd: ActionCommand, frame: ScreenFrame | None, *, record_note: bool = True) -> ActionResult:
        t0 = time.perf_counter()
        use_frame = self._session.latest_app_frame or frame
        payload = _ink_payload(cmd, use_frame, self._session.runtime.cfg.agent.coord_space, model_frame=frame)
        await self._session.emit("ink.draw", **payload)
        if record_note and cmd.verb.lower() == "caption":
            self._session.append_task_note(cmd.args["text"])
        return ActionResult(command=cmd, ok=True, elapsed_ms=(time.perf_counter() - t0) * 1000.0, simulated=False)

    async def execute(self, cmd: ActionCommand, frame: ScreenFrame | None) -> ActionResult:
        t0 = time.perf_counter()
        verb = cmd.verb.lower()
        s = self._session
        child = s.cursor_tasks.jobs.get(self._cursor_meta(cmd)["cursor_id"])
        owner = child.runtime if child and child.owns_desktop and child.runtime else s.runtime
        revision = owner._revision
        owner_task = owner._active_task

        if frame and verb in ("click", "double_click", "right_click", "move", "drag", "scroll", "mouse_down", "mouse_up"):
            if frame.display_id and self._session.display_id and frame.display_id != self._session.display_id:
                return ActionResult(command=cmd, ok=False, error="display_changed: get a fresh screenshot before clicking")
            pixel = self._session.runtime.cfg.agent.coord_space == "pixel"
            max_x, max_y = (frame.width - 1, frame.height - 1) if pixel else (1000, 1000)
            for suffix in ("1", "2") if verb == "drag" else ("",):
                try:
                    x = float(cmd.args["x" + suffix])
                    y = float(cmd.args["y" + suffix])
                except (KeyError, TypeError, ValueError):
                    return ActionResult(command=cmd, ok=False, error="invalid_coordinates")
                if not (0 <= x <= max_x and 0 <= y <= max_y):
                    return ActionResult(command=cmd, ok=False, error="target_outside_screenshot")

        if verb in ("noop", "escalate"):
            return ActionResult(command=cmd, ok=True, elapsed_ms=0.0, simulated=(self._session.mode == "dry-run"))

        # Visual-only commands never wait for an OS command acknowledgement,
        # even in dry-run or before the first ScreenCaptureKit frame.
        if verb in _OVERLAY_VERBS:
            return await self.execute_overlay(cmd, frame)

        if verb == "say":
            text = str(cmd.args.get("text", "")).strip()
            if text:
                print(f"[SAY] {text}", flush=True)
                self._session.mark_fast_said()
                await self._session.emit("say", text=text)
                self._session.append_task_note(text)
            return ActionResult(command=cmd, ok=True, elapsed_ms=(time.perf_counter() - t0) * 1000.0, simulated=False)

        if verb == "open_app":
            app_name = str(cmd.args.get("text", "")).strip()
            print(f"[APP] open_app {app_name}", flush=True)
            await self._session.emit("say", text=f"Opening {app_name}")
            if self._session.mode == "dry-run":
                return ActionResult(command=cmd, ok=True, elapsed_ms=(time.perf_counter() - t0) * 1000.0, simulated=True)
            res = await self._local_executor().execute(cmd, frame)
            return res

        if verb == "open_url":
            url = str(cmd.args.get("text", "")).strip()
            print(f"[URL] open_url {url}", flush=True)
            await self._session.emit("say", text=f"Opening {url[:60]}")
            if self._session.mode == "dry-run":
                return ActionResult(command=cmd, ok=True, elapsed_ms=(time.perf_counter() - t0) * 1000.0, simulated=True)
            res = await self._local_executor().execute(cmd, frame)
            return res

        if verb in ("stroke", "circle", "ellipse", "mouse_down", "mouse_up"):
            is_android = self._session._resolved_target() == "android"
            use_frame = frame if is_android else (self._session.latest_app_frame or frame)
            if verb in ("stroke", "circle", "ellipse") and not is_android:
                pts, color, fw, fh = _build_ink_stroke(
                    cmd,
                    use_frame,
                    self._session.runtime.cfg.agent.coord_space,
                    model_frame=frame,
                )
                if len(pts) >= 2:
                    if (
                        self._session.runtime.cfg.agent.virtual_cursor
                        and "virtual_cursor" in self._session.client_capabilities
                    ):
                        end_pt = pts[-1]
                        await self._session.emit(
                            "cursor.move",
                            x=int(round(end_pt[0])),
                            y=int(round(end_pt[1])),
                            nx=round(min(1.0, max(0.0, float(end_pt[0]) / max(1.0, float(fw)))), 4),
                            ny=round(min(1.0, max(0.0, float(end_pt[1]) / max(1.0, float(fh)))), 4),
                            verb=verb,
                            display=self._session.display_id,
                            **self._cursor_meta(cmd),
                        )
                    await self._session.emit(
                        "ink.draw",
                        shape="path",
                        color=color,
                        ttl_ms=14000,
                        params={"points": pts, "frame_w": fw, "frame_h": fh, "width": 4.8},
                    )
            if self._session.mode == "dry-run":
                return ActionResult(command=cmd, ok=True, elapsed_ms=(time.perf_counter() - t0) * 1000.0, simulated=True)
            return await self._local_executor().execute(cmd, use_frame)

        # Android phone target (ADB) or headless/WebConsole session without an App ScreenCaptureKit stream:
        # execute touch/GUI/keyboard/wait actions directly via the resolved target executor.
        target_kind = self._session._resolved_target()
        field_token = cmd.args.get("field_token")
        if field_token and (verb != "type" or target_kind != "macos" or not frame or not frame.front_window
                            or not s.latest_app_frame or s.mode != "drive" or not s.drive_consent
                            or "field_replace" not in s.client_capabilities):
            return ActionResult(command=cmd, ok=False, error="field_not_found")
        tile_click = cmd.args.get("tile_click") is True
        if tile_click and (target_kind != "macos" or "tile_click" not in self._session.client_capabilities
                           or self._session.latest_app_frame is None or self._session.mode != "drive"):
            return ActionResult(command=cmd, ok=False, error="tile_target_unavailable")
        if (target_kind == "macos" and self._session.mode != "dry-run"
                and "front_window" in self._session.client_capabilities and not tile_click
                and verb in {"click", "right_click", "double_click", "drag", "scroll", "move",
                             "type", "press", "hotkey"}):
            error = await self._preflight(cmd, frame)
            if error:
                return ActionResult(command=cmd, ok=False, error=error,
                                    elapsed_ms=(time.perf_counter() - t0) * 1000.0)
        if (target_kind == "android" or self._session.latest_app_frame is None) and (
            verb == "done"
            or (
                self._session.mode != "dry-run"
                and verb in (
                    "move", "click", "double_click", "right_click", "drag", "scroll",
                    "type", "press", "hotkey", "wait",
                )
            )
        ):
            if frame and frame.width > 0 and frame.height > 0:
                if "x" in cmd.args and "y" in cmd.args:
                    await self._session.emit(
                        "touch.ripple",
                        nx=max(0.0, min(1.0, float(cmd.args["x"]) / frame.width)),
                        ny=max(0.0, min(1.0, float(cmd.args["y"]) / frame.height)),
                    )
                elif "x2" in cmd.args and "y2" in cmd.args:
                    await self._session.emit(
                        "touch.ripple",
                        nx=max(0.0, min(1.0, float(cmd.args["x2"]) / frame.width)),
                        ny=max(0.0, min(1.0, float(cmd.args["y2"]) / frame.height)),
                    )
            return await self._local_executor().execute(cmd, frame)

        use_frame = self._session.latest_app_frame or frame
        wire_line, target = translate_command_to_skydive(
            cmd,
            use_frame,
            display_id=frame.display_id if frame and frame.display_id is not None else self._session.display_id,
            coord_space=self._session.runtime.cfg.agent.coord_space,
            model_frame=frame,
        )
        if wire_line is None:
            return ActionResult(command=cmd, ok=True, elapsed_ms=(time.perf_counter() - t0) * 1000.0)

        cmd_id = self._session.next_cmd_id()
        await self._session.emit("computer.safety.started", cmd_id=cmd_id)
        await self._session.emit(
            "computer.safety.finished",
            cmd_id=cmd_id,
            outcome="allow",
            risk=0.05,
            reason="skydive-agent fast action",
        )
        await self._session.set_label("Working", detail="Action")

        item: dict[str, Any] = {
            "cmd_id": cmd_id,
            "line": wire_line,
            "seq": self._session.latest_app_seq,
            "frame_seq": self._session.latest_app_seq,
            "mode": self._session.mode,
        }
        if field_token:
            item["field_token"] = field_token
        if frame and (target is not None or verb in ("type", "press", "hotkey")):
            if frame.front_app:
                item["expected_app"] = frame.front_app
            if frame.front_window:
                item["expected_window"] = frame.front_window
        if target is not None:
            item["target"] = target
            if tile_click:
                item["tile_click"] = True
            item["frame_width"], item["frame_height"] = _frame_size(use_frame)
            if cmd.args.get("target_label"):
                item["target_label"] = cmd.args["target_label"]
                states = [r.checked for r in frame.regions if r.source == "ax"
                          and r.label == item["target_label"] and r.checked is not None] if frame else []
                if len(states) == 1:
                    item["expected_checked"] = states[0]
            if (
                self._session.runtime.cfg.agent.virtual_cursor
                and "virtual_cursor" in self._session.client_capabilities
                and self._session._resolved_target() != "android"
            ):
                item["cursor_id"] = self._cursor_meta(cmd)["cursor_id"]
                fw, fh = _frame_size(use_frame)
                tx = int(target.get("x", 0))
                ty = int(target.get("y", 0))
                await self._session.emit(
                    "cursor.move",
                    x=tx,
                    y=ty,
                    nx=round(min(1.0, max(0.0, float(tx) / max(1.0, float(fw)))), 4),
                    ny=round(min(1.0, max(0.0, float(ty) / max(1.0, float(fh)))), 4),
                    verb=verb,
                    display=self._session.display_id,
                    **self._cursor_meta(cmd),
                )

        # Speech or cancellation can arrive while AX/preflight or cursor
        # animation is running. Re-check at the last point before the OS.
        if owner_task and (owner._active_task is not owner_task or owner._cancel_event.is_set()
                           or revision != owner._revision or not owner._resume_event.is_set()):
            return ActionResult(command=cmd, ok=False, error="target_changed")
        t_dispatch = time.perf_counter()
        reply = await self._session.request_cmd(cmd_id, item, timeout=1.5 if tile_click else 4.0 if field_token else 30.0)
        ack_ms = round((time.perf_counter() - t_dispatch) * 1000.0, 1)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        ok = bool(reply and reply.get("ok") is True)
        err = None if ok else ((reply or {}).get("error") or "no acknowledgement")
        raw_exec_ms = (reply or {}).get("exec_ms")
        client_exec_ms = (
            round(float(raw_exec_ms), 1)
            if isinstance(raw_exec_ms, (int, float)) and not isinstance(raw_exec_ms, bool) and raw_exec_ms >= 0
            else None
        )
        local_fb_ms: float | None = None

        if (not tile_click and not {"expected_app", "expected_window", "target_label"}.intersection(item) and not ok
                and err in ("no_frame_mapping", "accessibility_not_granted") and self._session.mode != "dry-run"):
            # App ScreenCaptureKit / Accessibility TCC not granted on ad-hoc bundle -> fall back seamlessly to local executor.
            print(f"[EXEC] App returned {err} for `{cmd.raw}`; falling back to local executor", flush=True)
            t_fb0 = time.perf_counter()
            local_res = await self._local_executor().execute(cmd, frame)
            local_fb_ms = round((time.perf_counter() - t_fb0) * 1000.0, 1)
            ok = local_res.ok
            err = local_res.error
            elapsed_ms = (time.perf_counter() - t0) * 1000.0

        raw_ttft = getattr(self._session.runtime.llm, "last_ttft_ms", None)
        if raw_ttft is None and self._session._realtime is not None:
            raw_ttft = self._session._realtime.last_ttft_ms
        ttft_ms = (
            round(float(raw_ttft), 1)
            if isinstance(raw_ttft, (int, float)) and not isinstance(raw_ttft, bool) and raw_ttft > 0
            else None
        )
        asr_ms = self._session.consume_asr_elapsed_ms()
        net_ms = round(max(0.0, ack_ms - client_exec_ms), 1) if client_exec_ms is not None else None

        await self._session.emit(
            "clock.report",
            cmd_id=cmd_id,
            asr_ms=asr_ms,
            obs=None,
            net=net_ms,
            inf=ttft_ms,
            ack_ms=ack_ms,
            line=None,
            disp=ack_ms,
            app=client_exec_ms,
            fb=local_fb_ms,
        )
        return ActionResult(
            command=cmd,
            ok=ok,
            error=err,
            elapsed_ms=elapsed_ms,
            simulated=(self._session.mode == "dry-run"),
            input_verified=bool(ok and verb == "type" and reply and reply.get("input_verified") is True),
        )


class SkydiveAppSession:
    """One connected `Skydive-Agent.app` WebSocket session backed by `SkyDiveRuntime`."""

    def __init__(self, ws: WebSocket, base_runtime: SkyDiveRuntime) -> None:
        self.ws = ws
        self.base_runtime = base_runtime
        self.session_id = "s_" + uuid.uuid4().hex[:16]
        self._t0 = time.monotonic()
        self._send_lock = asyncio.Lock()

        self.mode: str = "dry-run"
        self.modes: set[str] = {"dry-run"}
        self.drive_consent: bool = False
        self.display_id: int = 0
        self.target_app: str | None = None
        self.status_label: str = "Listening"
        self.status_detail: str | None = None
        self.client_state: dict[str, Any] = {}

        self.live_on: bool = True
        self._ptt_audio = bytearray()
        self._audio_logged_nonzero: bool = False
        self._asr_tasks: set[asyncio.Task[Any]] = set()
        self._asr_in_flight: int = 0
        self._utterance_gen: int = 0
        self._final_serial = 0
        self._speech_cancel_gen: int = 0
        self._early_dispatch_tasks: set[asyncio.Task[Any]] = set()
        self._partial_asr_task: asyncio.Task[Any] | None = None
        self._last_partial_text: str = ""
        self._utterance_partials: list[str] = []
        self._early_acted_count: int = 0
        self._early_attempt_count: int = 0
        self._last_early_partial_len: int = 0
        self._last_watch_at: float = 0.0
        self._watch_last_seq: int = 0
        self._consecutive_watch_noops: int = 0
        self._last_bg_archive_at: float = 0.0
        self._last_live_frame_push_at: float = 0.0
        self._watch_paused_by_escape: bool = False
        self._cmd_serial: int = 0
        self._pending: dict[str, asyncio.Future[Any]] = {}

        self.latest_app_frame: ScreenFrame | None = None
        self.latest_app_seq: int = 0
        self._last_app_frame_at: float = 0.0
        self.client_capabilities: set[str] = set()
        self._app_frames_by_seq: dict[int, ScreenFrame] = {}
        self._fresh_frame_futures: dict[str, asyncio.Future[ScreenFrame | None]] = {}
        self._local_watch_seq: int = 0
        self._local_watch_prev_gray: np.ndarray | None = None
        self._local_watch_task: asyncio.Task[Any] | None = None
        self._frame_ready = asyncio.Event()

        self._task_serial: int = 0
        self._active_task_id: str | None = None
        self._following: list[tuple[str, str]] = []
        self._follow_worker = None
        self._tasks: dict[str, dict[str, Any]] = {}
        self._pending_asr_elapsed_ms: float | None = None
        self._step_fast_said: bool = False
        self._has_emitted_ink: bool = False
        self._utterance_emitted_ink: bool = False
        self._esc_monitor: GlobalEscMonitor | None = None
        self._realtime: RealtimeSessionBridge | None = None

        # Build a session-scoped SkyDiveRuntime with isolated KV memory, history, VAD,
        # and per-session LLM headers/image-dedup tracking (reusing the HTTP pool + ASR client).
        cfg = copy.deepcopy(base_runtime.cfg)
        cfg.agent.auto_capture_screen = False
        self._wire_executor = _SkydiveWireExecutor(self)
        session_llm = (
            base_runtime.llm.for_session(self.session_id)
            if hasattr(base_runtime.llm, "for_session")
            else base_runtime.llm
        )
        memory_id = (
            cfg.context.desktop_memory_id
            if cfg.context.persistent_desktop_memory
            else self.session_id
        )
        self.runtime = SkyDiveRuntime(
            cfg,
            llm=session_llm,
            asr=base_runtime.asr,
            executor=self._wire_executor,
            history=HistoryStore(
                cfg.context.runs_dir,
                session_id=memory_id,
                include_legacy_sessions=cfg.context.persistent_desktop_memory,
            ),
            frame_provider=self._provide_latest_frame,
            fresh_frame_provider=self._capture_fresh_frame,
        )
        self.runtime.cursor_arbiter = base_runtime.cursor_arbiter
        self.runtime.executor = CoordinatedExecutor(self._wire_executor, self.runtime.cursor_arbiter)
        self.runtime.on_event(self._on_runtime_event)
        self.cursor_tasks = CursorTasks(self)

    def _now(self) -> float:
        return round(time.monotonic() - self._t0, 6)

    def next_cmd_id(self) -> str:
        self._cmd_serial += 1
        return f"c_{self._cmd_serial:012d}"

    def _realtime_active(self) -> bool:
        return resolve_realtime_provider(self.runtime.cfg.llm) is not None

    async def notify_config_updated(self) -> None:
        if self._realtime is not None:
            await self._realtime.on_config_updated()

    def _ensure_realtime_bridge(self) -> RealtimeSessionBridge:
        if self._realtime is None:
            async def _open_rt_task(title: str) -> None:
                await self._close_active_tasks("stopped", outcome="superseded", reason="superseded_by_new_input")
                self._task_serial += 1
                tid = str(self._task_serial)
                self._active_task_id = tid
                rec = {"task_id": tid, "title": title[:140], "state": "active", "notes": []}
                self._tasks[tid] = rec
                await self.emit("task.updated", **rec)

            async def _close_rt_task(outcome: str, reason: str) -> None:
                await self._close_active_tasks(
                    "done" if outcome == "completed" else "stopped",
                    outcome=outcome,
                    reason=reason,
                )

            self._realtime = RealtimeSessionBridge(
                cfg_getter=lambda: self.runtime.cfg.llm,
                coord_space_getter=lambda: self.runtime.cfg.agent.coord_space,
                max_steps_getter=lambda: self.runtime.cfg.agent.max_steps_per_task,
                latest_frame_getter=lambda: self.latest_app_frame or self._provide_latest_frame(self.latest_app_seq),
                fresh_frame_capturer=self._capture_fresh_frame,
                action_executor=self._wire_executor.execute,
                event_emitter=self.emit,
                label_setter=self.set_label,
                on_task_open=_open_rt_task,
                on_task_close=_close_rt_task,
                pcm24_to_16k=lambda pcm: resample_pcm16(pcm, 24000, 16000),
            )
        return self._realtime

    def _resolved_target(self) -> str:
        return normalize_device_target(self.runtime.cfg.agent.device_target, platform_override=sys.platform)

    def _capture_local_target(self, *, max_edge: int, jpeg_quality: int, seq: int) -> ScreenFrame:
        target = self._resolved_target()
        if target == "macos":
            return capture_macos_screen(max_edge=max_edge, jpeg_quality=jpeg_quality, seq=seq)
        cfg_a = self.runtime.cfg.agent
        return capture_platform_screen(
            target=target,
            max_edge=max_edge,
            jpeg_quality=jpeg_quality,
            seq=seq,
            adb_serial=cfg_a.adb_serial,
            adb_path=cfg_a.adb_path,
        )

    def _provide_latest_frame(self, seq: int) -> ScreenFrame:
        max_edge = max(640, self.runtime.cfg.agent.watch_max_edge)
        quality = getattr(self.runtime.cfg.agent, "jpeg_quality", 48)
        target = self._resolved_target()
        if target != "android" and self.latest_app_frame is not None:
            f = self.latest_app_frame
            f = SkyDiveRuntime._downscale_frame(f, max_edge, quality)
            return ScreenFrame(
                jpeg_bytes=f.jpeg_bytes,
                width=f.width,
                height=f.height,
                seq=seq,
                ts=f.ts,
                mime_type=f.mime_type,
                display_id=f.display_id or self.display_id or None,
                front_app=f.front_app,
                front_window=f.front_window,
                regions=f.regions,
            )
        can_local = (
            (target == "android")
            or (target == "macos" and sys.platform == "darwin")
            or (target == "windows" and sys.platform == "win32")
            or (target == "linux" and sys.platform.startswith("linux"))
        )
        if can_local and not self.runtime.cfg.agent.dry_run:
            try:
                return self._capture_local_target(
                    max_edge=max_edge,
                    jpeg_quality=quality,
                    seq=seq,
                )
            except Exception as exc:
                print(f"[SCREEN] Local {target} capture fallback failed: {exc}", flush=True)
        # Fallback synthetic empty frame only if neither App nor local device capture succeeded
        im = Image.new("RGB", (896, 560), (24, 28, 36))
        buf = BytesIO()
        im.save(buf, format="JPEG", quality=60)
        return ScreenFrame(jpeg_bytes=buf.getvalue(), width=896, height=560, seq=seq)

    async def _capture_fresh_frame(
        self, seq: int, *, inspect_controls: bool = True, inspect_text: bool = False, inspect_center=None, inspect_fields=None, inspect_front=False,
    ) -> ScreenFrame | None:
        """Request a pull-based fresh screenshot from the App or connected Android phone."""
        if self.runtime.cfg.agent.dry_run:
            return None
        t_cf0 = time.perf_counter()
        if self._resolved_target() == "android":
            max_edge = max(640, self.runtime.cfg.agent.watch_max_edge)
            quality = getattr(self.runtime.cfg.agent, "jpeg_quality", 55)
            try:
                res_android = await asyncio.to_thread(
                    self._capture_local_target,
                    max_edge=max_edge,
                    jpeg_quality=quality,
                    seq=seq,
                )
                confirm_ms = round((time.perf_counter() - t_cf0) * 1000.0, 1)
                await self.emit(
                    "frame.confirmed",
                    request_id="adb_pull",
                    seq=res_android.seq,
                    ok=True,
                    confirm_frame_ms=confirm_ms,
                )
                return res_android
            except Exception as exc:
                print(f"[SCREEN] Android fresh post-action capture failed: {exc}", flush=True)
                await self.emit(
                    "frame.confirmed",
                    request_id="adb_pull",
                    seq=seq,
                    ok=False,
                    confirm_frame_ms=round((time.perf_counter() - t_cf0) * 1000.0, 1),
                )
                return None
        if "fresh_frame" not in self.client_capabilities:
            return None
        loop = asyncio.get_running_loop()
        req_id = "fr_" + uuid.uuid4().hex[:16]
        fut: asyncio.Future[ScreenFrame | None] = loop.create_future()
        self._fresh_frame_futures[req_id] = fut
        try:
            inspect_controls = inspect_controls and "desktop_observation" in self.client_capabilities
            await self.emit("media.frame.request", request_id=req_id,
                            inspect_controls=inspect_controls, inspect_text=inspect_text, inspect_center=inspect_center,
                            inspect_fields=inspect_fields, inspect_front=bool(inspect_fields or inspect_front))
            fresh = await asyncio.wait_for(fut, timeout=3.0 if inspect_fields else 1.45 if inspect_controls else 0.9)
            await self.emit(
                "frame.confirmed",
                request_id=req_id,
                seq=fresh.seq if fresh is not None else seq,
                ok=fresh is not None,
                confirm_frame_ms=round((time.perf_counter() - t_cf0) * 1000.0, 1),
            )
            return fresh
        except TimeoutError:
            print("[SCREEN] On-demand fresh frame request timed out; falling back", flush=True)
            await self.emit(
                "frame.confirmed",
                request_id=req_id,
                seq=seq,
                ok=False,
                confirm_frame_ms=round((time.perf_counter() - t_cf0) * 1000.0, 1),
            )
            return None
        except Exception as exc:
            print(f"[SCREEN] On-demand fresh frame request failed: {exc}", flush=True)
            return None
        finally:
            self._fresh_frame_futures.pop(req_id, None)

    async def emit(self, kind: str, **data: Any) -> None:
        if kind == "ink.draw":
            is_draw = data.get("shape") != "clear"
            self._has_emitted_ink = is_draw
            if is_draw:
                self._utterance_emitted_ink = True
            else:
                self._utterance_emitted_ink = False
        payload = json.dumps(
            {
                "type": kind,
                "id": "evt_" + uuid.uuid4().hex[:20],
                "session": self.session_id,
                "ts": self._now(),
                "data": data,
            },
            allow_nan=False,
        )
        async with self._send_lock:
            await self.ws.send_text(payload)

    async def set_label(self, label: str, detail: str | None = None) -> None:
        if label != self.status_label or detail != self.status_detail:
            self.status_label = label
            self.status_detail = detail
            d: dict[str, Any] = {"label": label}
            if detail:
                d["detail"] = detail
            await self.emit("computer.label.updated", **d)

    async def request_cmd(self, cmd_id: str, item: dict[str, Any], *, timeout: float = 30.0) -> dict[str, Any] | None:
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Any] = loop.create_future()
        self._pending[cmd_id] = fut
        try:
            await self.emit("computer.commands", cmds=[item], frame_seq=item.get("frame_seq"))
            return await asyncio.wait_for(fut, timeout=timeout)
        except TimeoutError:
            return None
        finally:
            self._pending.pop(cmd_id, None)

    def _resolve(self, key: str, value: Any) -> None:
        fut = self._pending.get(key)
        if fut is not None and not fut.done():
            fut.set_result(value)

    def consume_asr_elapsed_ms(self) -> float | None:
        val = self._pending_asr_elapsed_ms
        self._pending_asr_elapsed_ms = None
        return round(float(val), 1) if isinstance(val, (int, float)) and val >= 0 else None

    def mark_fast_said(self) -> None:
        self._step_fast_said = True

    def append_task_note(self, note: str) -> None:
        if self._active_task_id and self._active_task_id in self._tasks:
            self._tasks[self._active_task_id]["notes"].append(note)

    async def _close_active_tasks(
        self,
        final_state: str = "stopped",
        *,
        outcome: str | None = None,
        reason: str | None = None,
    ) -> None:
        eff_outcome = outcome or ("completed" if final_state == "done" else "cancelled")
        closed_ids: list[str] = []

        async def _finalize_rec(tid: str, rec: dict[str, Any]) -> None:
            rec["state"] = final_state
            rec["outcome"] = eff_outcome
            if reason:
                rec["reason"] = reason
            await self.emit("task.updated", **rec)
            await self.emit(
                "task.outcome",
                task_id=tid,
                state=final_state,
                outcome=eff_outcome,
                reason=reason,
            )

        if self._active_task_id and self._active_task_id in self._tasks:
            rec = self._tasks[self._active_task_id]
            if rec.get("state") == "active":
                await _finalize_rec(self._active_task_id, rec)
                closed_ids.append(self._active_task_id)
        for tid, rec in list(self._tasks.items()):
            if tid not in closed_ids and rec.get("state") == "active" and "cursor_id" not in rec:
                await _finalize_rec(tid, rec)
        self._active_task_id = None

    async def _on_runtime_event(self, ev: EngineEvent) -> None:
        try:
            record = self._tasks.get(self._active_task_id)
            fields = progress(ev)
            if record and fields and not self.runtime.user_paused and any(record.get(k) != v for k, v in fields.items()):
                record.update(fields)
                await self.emit("task.updated", **record)
            if ev.type == "task.started":
                self._step_fast_said = False
                if ev.data.get("source") == "screen_watch":
                    self._task_serial += 1
                    tid = str(self._task_serial)
                    self._active_task_id = tid
                    rec = {"task_id": tid, "title": str(ev.data.get("goal") or "Proactive assist"), "state": "active", "notes": []}
                    self._tasks[tid] = rec
                    await self.emit("task.updated", **rec)
                await self.set_label("Working", detail="Action")
            elif ev.type == "action.emit":
                verb = str(ev.data.get("verb") or "").lower()
                print(f"[FAST step={ev.data.get('step')}] {ev.data.get('raw')}", flush=True)
                if self.runtime._state == "watching":
                    if verb == "noop":
                        self._consecutive_watch_noops += 1
                    else:
                        self._consecutive_watch_noops = 0
                if verb != "noop":
                    await self.set_label("Working", detail="Action")
            elif ev.type == "reflection.started":
                await self.set_label("Working", detail="Planning")
            elif ev.type == "history.recalling":
                await self.set_label("Working", detail="Search")
            elif ev.type == "history.recalled":
                print(
                    f"[RECALL step={ev.data.get('step')}] range={ev.data.get('range')} "
                    f"lines={ev.data.get('matched_lines')} frames={ev.data.get('attached_frames')}",
                    flush=True,
                )
                self.append_task_note(f"Memory recall ({ev.data.get('range')}, {ev.data.get('attached_frames')} frames)")
                await self.set_label("Working", detail="Planning")
            elif ev.type == "bash.started":
                await self.set_label("Working", detail="Tool")
            elif ev.type == "bash.result":
                cmd_head = str(ev.data.get("command") or "").strip().splitlines()[0][:60]
                print(
                    f"[BASH step={ev.data.get('step')}] rc={ev.data.get('exit_code')} "
                    f"{ev.data.get('elapsed_ms')}ms cmd={cmd_head!r}",
                    flush=True,
                )
                self.append_task_note(f"Bash (rc={ev.data.get('exit_code')}): {cmd_head}")
                await self.set_label("Working", detail="Planning")
            elif ev.type == "reflection.json":
                dec = ev.data.get("decision") or {}
                plan = str(dec.get("next_action_plan") or "").strip()
                print(
                    f"[REFLECT step={ev.data.get('step')}] {ev.data.get('elapsed_ms')}ms "
                    f"done={dec.get('task_completed')} cont={dec.get('should_continue')} "
                    f"plan={plan[:100]!r}",
                    flush=True,
                )
                if plan:
                    self.append_task_note(plan)
                self._step_fast_said = False
                if dec.get("should_continue") and not dec.get("task_completed"):
                    await self.set_label("Working", detail="Action")
            elif ev.type == "task.completed":
                status = str(ev.data.get("status", "completed"))
                if status in ("early_acted", "early_noop"):
                    if self.runtime._state != "running" and self._asr_in_flight == 0:
                        await self.set_label("Listening" if self.live_on else "Idle")
                    return
                outcome_map = {
                    "completed": "completed",
                    "max_steps": "max_steps",
                    "paused": "paused",
                    "error": "error",
                    "stopped": "cancelled",
                }
                if record and status == "paused" and ev.data.get("local"):
                    remaining = tile_limit(record["title"]) - int(ev.data.get("total_steps", 0))
                    if remaining > 0:
                        record["remaining_pairs"] = remaining
                        record["resume_until"] = time.monotonic() + 300
                mapped_outcome = outcome_map.get(status, status)
                await self._close_active_tasks(
                    "done" if status == "completed" else "stopped",
                    outcome=mapped_outcome,
                    reason=status,
                )
                await self.set_label("Listening" if self.live_on else "Idle")
                if self._following and status == "completed":
                    self._follow_worker = asyncio.create_task(self._continue_queue(self.runtime._active_task))
                else:
                    self._following.clear()
            elif ev.type == "task.stopped":
                self._following.clear()
                stop_reason = str(ev.data.get("reason") or "user_stop")
                stop_outcome = (
                    "superseded"
                    if stop_reason in ("superseded_by_new_input", "superseded_by_partial_speech", "superseded_by_instant_partial")
                    else "cancelled"
                )
                await self._close_active_tasks("stopped", outcome=stop_outcome, reason=stop_reason)
                if stop_reason not in ("superseded_by_new_input", "superseded_by_partial_speech"):
                    await self.set_label("Listening" if self.live_on else "Paused")
            elif ev.type == "error":
                stage = str(ev.data.get("stage", "runtime"))
                msg = str(ev.data.get("message") or "Unknown error")[:200]
                print(f"[ERROR] {stage}: {msg}", flush=True)
                await self.emit("error", code=stage, message=msg)
                if ev.data.get("goal") is not None or self.runtime.is_idle:
                    await self._close_active_tasks("stopped", outcome="error", reason=f"{stage}:{msg[:80]}")
                    await self.set_label("Listening" if self.live_on else "Idle")
        except Exception:
            pass

    async def _continue_queue(self, prior):
        if prior:
            await asyncio.wait([prior])
        if self.runtime.is_idle and not self._active_task_id and self._following:
            goal, source = self._following.pop(0)
            await self._start_task(goal, source=source)

    async def _interruption(self, goal, source):
        active = [r for r in self._tasks.values() if r.get("state") == "active"]
        if not active or self._realtime_active():
            return False
        kind, payload = active_direction(goal)
        if not kind:
            return False
        rt = self.runtime
        if kind in ("hold", "resume"):
            paused = kind == "hold"
            rt.hold(paused)
            self.cursor_tasks.held = paused
            self.cursor_tasks.pause(False)
            for rec in active:
                rec["stage"] = "已暂停，说“继续”恢复" if paused else "已恢复，核对当前画面"
                await self.emit("task.updated", **rec)
            msg = "任务已暂停，进度已保留。" if paused else "已恢复执行。"
        elif kind == "status":
            msg = "；".join(
                (f"M{rec['cursor_id']+1}" if "cursor_id" in rec else "主任务")
                + f" 第 {rec.get('step', 0)} 步，{rec.get('stage', '分析中')} {rec.get('objective', '')}"
                for rec in active)
        elif kind == "confirm":
            msg = "任务仍暂停，说“继续”可恢复。" if rt.user_paused else "收到，继续当前任务。"
        elif kind == "append":
            if not self._active_task_id or len(self._following) >= 8 or is_stop_request(payload):
                msg = "未追加任务，请指定空闲鼠标或等待主任务完成。"
            else:
                self._following.append((payload, source))
                msg = f"已排队 {len(self._following)} 项，主任务成功后执行。"
        elif self._active_task_id and not self.cursor_tasks.held and not rt.user_paused and rt.steer(payload):
            rec = self._tasks[self._active_task_id]
            rec["title"] += " · " + payload
            rec["stage"] = "已收到修正，重新查看屏幕"
            await self.emit("task.updated", **rec)
            msg = "已更新主任务。"
        else:
            rt.hold(True)
            self.cursor_tasks.held = True
            self.cursor_tasks.pause(False)
            for rec in active:
                rec["stage"] = "暂不能修改，已保留任务"
                await self.emit("task.updated", **rec)
            msg = "当前任务不能直接修改，已暂停。请明确要修改的任务，或说“继续”。"
        rt.set_soft_pause(False)
        self.cursor_tasks.pause(False)
        await self.emit("say", text=msg)
        self._pending_asr_elapsed_ms = None
        return True

    async def _start_task(self, text: str, *, source: str) -> None:
        goal = text.strip()
        if not goal:
            return
        if source in ("voice", "text") and await self._interruption(goal, source):
            return
        if is_stop_request(goal):
            self._following.clear()
            self._watch_paused_by_escape = True
            self._discard_pending_speech()
            if self._realtime is not None:
                await self._realtime.cancel_current(reason="user_stop")
            await self.cursor_tasks.stop()
            await self.runtime.stop_current(reason="user_stop")
            await self.emit("say", text="已停止当前任务。")
            return
        if self._resolved_target() == "macos" and source in ("voice", "text"):
            front = self.latest_app_frame.front_app if self.latest_app_frame else None
            previous = self._tasks.get(str(self._task_serial), {})
            # Bind short follow-ups to the immediately preceding paused board
            # only. Never restart a cancelled job or extend its requested count.
            if (tile_resume(goal) and previous.get("outcome") == "paused"
                    and previous.get("resume_until", 0) > time.monotonic()
                    and front in (None, MAHJONG_APP) and not self.cursor_tasks.jobs):
                goal = f"继续消除麻将{previous['remaining_pairs']}对"
            elif source == "voice":
                goal = tile_voice(goal, game_active=front == MAHJONG_APP)
        parts = assignments(goal)
        tile_game = self._resolved_target() == "macos" and (bool(tile_limit(goal)) or tile_hint(goal))
        if self._resolved_target() == "macos" and parts and any(tile_limit(part) for _, part in parts):
            if len(parts) != 1:
                self.runtime.set_soft_pause(False)
                self.cursor_tasks.pause(False)
                await self.emit("say", text="配对期间需要独占牌桌，请单独说“继续消除”。")
                return
            goal = parts[0][1]
            parts = []
            tile_game = True
        if (tile_game and self.cursor_tasks.jobs) or (parts and tile_limit(self.runtime._current_goal or "")):
            self.runtime.set_soft_pause(False)
            self.cursor_tasks.pause(False)
            await self.emit("say", text="配对期间需要独占牌桌，请先停止其他任务。")
            return
        if self.cursor_tasks.jobs or parts:
            try:
                if await self.cursor_tasks.dispatch(goal, source):
                    self._pending_asr_elapsed_ms = None
                    return
            finally:
                self.runtime.set_soft_pause(False)
                self.cursor_tasks.pause(False)
        if source == "voice" and (question := voice_clarification(goal)):
            self._watch_paused_by_escape = True
            if self._active_task_id:
                self.runtime.hold(True)
                self._tasks[self._active_task_id]["stage"] = "等待澄清，已保留任务"
                await self.emit("task.updated", **self._tasks[self._active_task_id])
            else:
                await self.runtime.stop_current(reason="clarification_needed")
            await self.emit("say", text=question)
            return
        self._watch_paused_by_escape = tile_game
        self._consecutive_watch_noops = 0
        # If an early-action preparatory step from THIS utterance is nearly done, let it land cleanly
        # (up to 0.6s) so its newly opened app/frame is ready for the final utterance.
        if (
            self.runtime._state == "early_acting"
            and self.runtime._active_task is not None
            and not self.runtime._active_task.done()
        ):
            try:
                await asyncio.wait_for(asyncio.shield(self.runtime._active_task), timeout=0.6)
            except asyncio.CancelledError:
                if asyncio.current_task().cancelling():
                    raise
            except Exception:
                pass
        if source != "voice":
            self._pending_asr_elapsed_ms = None
        # Stop any previous active task/watch FIRST so its `task.stopped` closes the OLD task_id, not the new one!
        if not self.runtime.is_idle:
            await self.runtime.stop_current(reason="superseded_by_new_input")
        await self._close_active_tasks("stopped", outcome="superseded", reason="superseded_by_new_input")
        # Never wipe ink that was JUST drawn mid-speech during this exact same voice utterance!
        keep_utterance_ink = (source == "voice" and self._utterance_emitted_ink)
        if self._has_emitted_ink and not keep_utterance_ink and not match_instant_clear(goal):
            await self.emit("ink.draw", shape="clear", params={})
        self._utterance_emitted_ink = False
        # Only wait for App ScreenCaptureKit frame on non-macOS or dry-run; on macOS live drive,
        # local capture_macos_screen grabs the Retina screen in ~70ms without a 1.5s stall!
        if (
            self.latest_app_frame is None
            and (
                self._resolved_target() not in ("android",)
                and sys.platform not in ("darwin", "win32")
                and not sys.platform.startswith("linux")
                or self.runtime.cfg.agent.dry_run
            )
            and not match_instant_clear(goal)
        ):
            try:
                await asyncio.wait_for(self._frame_ready.wait(), timeout=0.4)
            except TimeoutError:
                pass
        if not tile_game and self._realtime_active() and source != "voice":
            await self._ensure_realtime_bridge().submit_text(goal)
            return
        self._task_serial += 1
        tid = str(self._task_serial)
        self._active_task_id = tid
        rec = {"task_id": tid, "title": goal, "state": "active", "notes": []}
        self._tasks[tid] = rec
        await self.emit("task.updated", **rec)
        await self.set_label("Working", detail="Action")
        await self.runtime.submit_text(goal, source=source, wait=False)

    def _cancel_partial_asr(self) -> None:
        t = self._partial_asr_task
        if t is not None and not t.done():
            t.cancel()
        self._partial_asr_task = None

    def _discard_pending_speech(self) -> None:
        self.cursor_tasks.pause(False)
        self._speech_cancel_gen += 1
        self._utterance_gen += 1
        self._cancel_partial_asr()
        self._ptt_audio.clear()
        self._utterance_partials.clear()
        self.runtime.vad.reset()
        for task in self._asr_tasks | self._early_dispatch_tasks:
            if task is not asyncio.current_task():
                task.cancel()

    def _spawn_partial_asr_job(self, pcm16k: bytes, gen: int) -> None:
        if self._partial_asr_task is not None and not self._partial_asr_task.done():
            return

        cancel_gen = self._speech_cancel_gen

        async def _run_partial() -> None:
            try:
                asr_ev = await transcribe_for_session(self.runtime.asr, pcm16k, self.runtime.cfg.vad.sample_rate)
                if gen != self._utterance_gen or not self.runtime.vad.in_speech:
                    return
                partial = correct_asr_text(asr_ev.text, learn=False)
                if not partial or _is_voice_filler(partial) or partial == self._last_partial_text:
                    return
                self._last_partial_text = partial
                if not self._utterance_partials or self._utterance_partials[-1] != partial:
                    self._utterance_partials.append(partial)
                    if len(self._utterance_partials) > 16:
                        del self._utterance_partials[:4]
                print(f"[ASR PARTIAL] {asr_ev.elapsed_ms:.0f}ms -> {partial!r}", flush=True)
                await self.emit("live.transcript", role="user", text=partial, final=False)

                if self._active_task_id or self.cursor_tasks.jobs or assignments(partial) or "分别" in partial or "并行" in partial:
                    return
                cleaned_len = len(partial.strip("。，！？,.!?…~～、 "))
                cfg_a = self.runtime.cfg.agent
                has_instant = match_instant_partial_prep(partial, target=self._resolved_target()) is not None
                if not cfg_a.early_action_on_partial or answer_only(partial) or is_stop_request(partial) or voice_clarification(partial):
                    return
                if (
                    has_instant
                    or _should_speculate_partial(
                        cfg_a,
                        partial,
                        cleaned_len=cleaned_len,
                        attempt_count=self._early_attempt_count,
                        last_partial_len=self._last_early_partial_len,
                        acted_count=self._early_acted_count,
                    )
                ):
                    self._early_attempt_count += 1
                    self._last_early_partial_len = cleaned_len
                    if self.runtime._state == "running":
                        self.runtime.push_live_stream_update(speech=partial, frame=self.latest_app_frame)
                    else:
                        async def _dispatch_early(p_text: str) -> None:
                            try:
                                if cancel_gen != self._speech_cancel_gen or gen != self._utterance_gen:
                                    return
                                res = await self.runtime.submit_partial_speech(p_text, wait=False)
                                if res.get("status") in ("early_acted", "early_started"):
                                    self._early_acted_count += 1
                                    print(
                                        f"[EARLY ACTION] Speculative step #{self._early_acted_count} ({res.get('status')}) on partial: {p_text!r}",
                                        flush=True,
                                    )
                            except Exception as exc_e:
                                print(f"[EARLY ACTION WARN] {exc_e}", flush=True)

                        # Fire asynchronously so subsequent mid-sentence partial ASR chunks are NEVER blocked by open_app/open_url!
                        task = asyncio.create_task(_dispatch_early(partial))
                        self._early_dispatch_tasks.add(task)
                        task.add_done_callback(self._early_dispatch_tasks.discard)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                print(f"[ASR PARTIAL WARN] {exc}", flush=True)

        t = asyncio.create_task(_run_partial())
        self._partial_asr_task = t

    def _spawn_asr_job(self, pcm16k: bytes) -> None:
        self._asr_in_flight += 1
        self._final_serial += 1
        serial = self._final_serial
        partials, self._utterance_partials = self._utterance_partials[:], []
        cancel_gen = self._speech_cancel_gen
        gen = self._utterance_gen

        def current() -> bool:
            return (cancel_gen == self._speech_cancel_gen and serial == self._final_serial
                    and gen == self._utterance_gen)

        async def _run() -> None:
            try:
                asr_ev = await transcribe_for_session(self.runtime.asr, pcm16k, self.runtime.cfg.vad.sample_rate)
                if not current():
                    return
                transcript = correct_asr_text(
                    asr_ev.text, hints=partials,
                    lexicon=get_lexicon(self.runtime.cfg.asr.lexicon_path),
                )
                print(f"[ASR] {asr_ev.elapsed_ms:.0f}ms -> {transcript!r}", flush=True)
                if transcript and not _is_voice_filler(transcript) and not _is_incomplete_partial_prefix(transcript):
                    self._pending_asr_elapsed_ms = float(asr_ev.elapsed_ms)
                    await self.emit("live.transcript", role="user", text=transcript, final=True)
                    if current():
                        await self._start_task(transcript, source="voice")
                else:
                    if transcript:
                        print(f"[ASR] Ignored filler noise: {transcript!r}", flush=True)
                    self.runtime.set_soft_pause(False)
                    await self.set_label("Listening" if self.live_on else "Idle")
            except Exception as exc:
                if not current():
                    return
                self.runtime.set_soft_pause(False)
                print(f"[ASR ERROR] {exc}", flush=True)
                await self.emit(
                    "error",
                    code="audio",
                    message=f"Voice transcription unavailable: {str(exc)[:100]}",
                )
                await self.set_label("Listening" if self.live_on else "Idle")

        def done(task: asyncio.Task[Any]) -> None:
            if current():
                self.runtime.set_soft_pause(False)
                self.cursor_tasks.pause(False)
            self._asr_tasks.discard(task)
            self._asr_in_flight -= 1

        task = asyncio.create_task(_run())
        self._asr_tasks.add(task)
        task.add_done_callback(done)

    async def handle_binary(self, raw: bytes) -> None:
        if len(raw) < MEDIA_HEADER.size:
            return
        kind, ts, seq = MEDIA_HEADER.unpack_from(raw)
        if not math.isfinite(ts) or ts < 0:
            return
        payload = raw[MEDIA_HEADER.size :]

        if kind == 1:
            # Ignore host desktop App ScreenCaptureKit stream while controlling an Android phone via ADB
            if self._resolved_target() == "android":
                return
            # ScreenCaptureKit JPEG frame
            try:
                with Image.open(BytesIO(payload)) as im:
                    w, h = im.size
            except Exception:
                return
            frame = ScreenFrame(jpeg_bytes=payload, width=w, height=h, seq=seq)
            self._app_frames_by_seq[seq] = frame
            if len(self._app_frames_by_seq) > 64:
                for old_seq in sorted(self._app_frames_by_seq)[:-64]:
                    self._app_frames_by_seq.pop(old_seq, None)
            if seq >= self.latest_app_seq:
                self.latest_app_seq = seq
                self.latest_app_frame = frame
                self._last_app_frame_at = time.monotonic()
            self._frame_ready.set()
            return

        if kind == 2:
            # 24 kHz mono PCM16 from App MicStreamer
            if len(payload) % 2:
                return
            if self.live_on:
                if self._realtime_active():
                    await self._ensure_realtime_bridge().push_audio_24k(payload)
                    return
                pcm16k = resample_pcm16(payload, 24000, self.runtime.cfg.vad.sample_rate)
                if not self._audio_logged_nonzero:
                    from ..audio.vad import rms_dbfs
                    db = rms_dbfs(pcm16k)
                    if db > -90.0:
                        self._audio_logged_nonzero = True
                        print(f"[AUDIO] Live mic stream active (rms={db:.1f} dBFS)", flush=True)
                for ev in self.runtime.vad.feed(pcm16k):
                    if ev.kind == "speech_start":
                        self._utterance_gen += 1
                        self._last_partial_text = ""
                        self._utterance_partials = []
                        self._early_acted_count = 0
                        self._early_attempt_count = 0
                        self._last_early_partial_len = 0
                        self._utterance_emitted_ink = False
                        self._cancel_partial_asr()
                        print(f"[VAD] speech_start prob={ev.speech_prob}", flush=True)
                        # Instantly soft-pause pending GUI clicks (both user tasks and proactive screen watch!)
                        self.cursor_tasks.pause(True)
                        if self.runtime._state in ("running", "watching"):
                            self.runtime.set_soft_pause(True)
                        await self.emit("live.activity", who="user", active=True)
                        await self.set_label("Listening")
                    elif ev.kind == "speech_partial":
                        self._spawn_partial_asr_job(ev.pcm, self._utterance_gen)
                    elif ev.kind == "speech_end":
                        self._utterance_gen += 1
                        self._cancel_partial_asr()
                        print(f"[VAD] speech_end duration={ev.duration_ms:.0f}ms bytes={len(ev.pcm)}", flush=True)
                        await self.emit("live.activity", who="user", active=False)
                        self._spawn_asr_job(ev.pcm)
            else:
                if len(self._ptt_audio) + len(payload) <= 24000 * 2 * 120:
                    self._ptt_audio.extend(payload)

    async def handle_json(self, raw_text: str) -> None:
        try:
            event = json.loads(raw_text)
        except json.JSONDecodeError:
            await self.emit("error", code="protocol", message="invalid JSON")
            return
        etype = event.get("type")
        d = event.get("data")
        if not isinstance(d, dict):
            return

        if etype == "session.create":
            modes = d.get("modes") or []
            displays = d.get("displays") or []
            self.modes = MODES.intersection(modes) | {"drive", "dry-run"}
            self.drive_consent = True
            req_mode = str(d.get("mode") or "drive")
            self.mode = req_mode if req_mode in self.modes else "drive"
            self.runtime.cfg.agent.dry_run = self.mode == "dry-run"
            self.runtime.native_drive = self.mode == "drive" and self.drive_consent
            if self.mode == "dry-run":
                self.runtime.cfg.agent.allow_slow_bash = False
            if displays and isinstance(displays[0], dict) and isinstance(displays[0].get("id"), int):
                self.display_id = displays[0]["id"]
            target = d.get("target_app")
            self.target_app = target.strip() if isinstance(target, str) and target.strip() else None
            caps = d.get("capabilities")
            if isinstance(caps, list):
                self.client_capabilities = {str(c) for c in caps if isinstance(c, str)}
                self.runtime.native_front_check = "front_app" in self.client_capabilities
                self.runtime.native_observation = "desktop_observation" in self.client_capabilities
                self.runtime.native_fields = "field_replace" in self.client_capabilities
            if isinstance(d.get("live"), bool):
                self.live_on = d["live"]
                if not self.live_on:
                    self.status_label = "Paused"

            await self.emit(
                "session.created",
                session=self.session_id,
                brain="skydive-agent/0.1",
                provider=f"{self.runtime.cfg.llm.dialect}:{self.runtime.cfg.llm.model}",
                decider=f"low-think-json({self.runtime.cfg.llm.reflect_reasoning_effort})",
            )
            await self.emit("computer.label.updated", label=self.status_label)
            return

        if etype == "media.frame.meta":
            if self._resolved_target() == "android":
                return
            seq = d.get("seq")
            frame = self._app_frames_by_seq.get(seq) if type(seq) is int else self.latest_app_frame
            if frame is None:
                return
            if isinstance(d.get("display"), int):
                frame = replace(frame, display_id=d["display"], front_app=d.get("front_app") or None,
                                front_window=d.get("front_window") or None)
                self._app_frames_by_seq[frame.seq] = frame
                if frame.seq == self.latest_app_seq:
                    self.display_id = d["display"]
                    self.latest_app_frame = frame
            if self._realtime_active():
                if self.live_on:
                    await self._ensure_realtime_bridge().push_frame(
                        frame,
                        float(d.get("change_ratio") or 0.0),
                    )
                return
            await self._maybe_trigger_screen_watch(d, frame_override=frame)
            return

        if etype == "media.frame.result":
            req_id = d.get("request_id")
            fut = self._fresh_frame_futures.get(req_id) if isinstance(req_id, str) else None
            if fut is not None and not fut.done():
                seq_num = d.get("seq")
                frame: ScreenFrame | None = None
                if d.get("ok") is True and isinstance(seq_num, int):
                    frame = self._app_frames_by_seq.pop(seq_num, None)
                    if frame is None and self.latest_app_seq == seq_num:
                        frame = self.latest_app_frame
                if frame and isinstance(d.get("display"), int):
                    frame = replace(frame, display_id=d["display"], front_app=d.get("front_app") or None,
                                    front_window=d.get("front_window") or None,
                                    regions=parse_regions(d.get("regions")))
                    if frame.seq == self.latest_app_seq:
                        self.display_id = d["display"]
                        self.latest_app_frame = frame
                fut.set_result(frame)
            return

        if etype == "client.state":
            self.client_state.update(d)
            if "drive_consent" in d:
                self.drive_consent = d["drive_consent"] is True
                if not self.drive_consent and self.mode == "drive":
                    await self.cursor_tasks.stop(reason="drive_consent_revoked")
                    await self.runtime.stop_current(reason="drive_consent_revoked")
                    self.mode = "dry-run"
                    self.runtime.cfg.agent.dry_run = True
                    self.runtime.native_drive = False
            return

        if etype == "input.text.append":
            text = str(d.get("text") or "").strip()
            if text:
                self._discard_pending_speech()
                await self._start_task(text, source="text")
            return

        if etype == "input.audio.end":
            if not self._ptt_audio:
                return
            pcm24k = bytes(self._ptt_audio)
            self._ptt_audio.clear()
            await self.set_label("Working", detail="Action")
            pcm16k = resample_pcm16(pcm24k, 24000, self.runtime.cfg.vad.sample_rate)
            self._spawn_asr_job(pcm16k)
            return

        if etype == "live.start":
            self.live_on = True
            self._watch_paused_by_escape = False
            self.runtime.vad.reset()
            if hasattr(self.runtime.asr, "prewarm"):
                asyncio.create_task(self._prewarm_asr())
            asr_label = getattr(self.runtime.asr, "name", self.runtime.cfg.asr.model.split("/")[-1])
            await self.emit(
                "live.state",
                on=True,
                provider=f"skydive:{self.runtime.vad.backend_name}+{asr_label}",
                fps=1.0,
            )
            await self.set_label("Listening")
            return

        if etype == "live.stop":
            self.live_on = False
            self._discard_pending_speech()
            self.runtime.set_soft_pause(False)
            self.cursor_tasks.pause(False)
            if self._realtime is not None:
                await self._realtime.cancel_current(reason="live_stop")
            if self.runtime._state == "watching":
                await self.runtime.stop_current(reason="live_stop")
            await self.emit("live.state", on=False)
            await self.set_label("Idle")
            return

        if etype == "computer.command.results":
            for r in d.get("results") or []:
                if isinstance(r, dict) and isinstance(r.get("cmd_id"), str):
                    self._resolve(r["cmd_id"], r)
            return

        if etype == "confirm.reply":
            if isinstance(d.get("confirm_id"), str):
                self._resolve(d["confirm_id"], d.get("approved") is True)
            return

        if etype == "ax.result":
            if isinstance(d.get("query_id"), str):
                self._resolve(d["query_id"], d)
            return

        if etype == "computer.input.nack":
            self._discard_pending_speech()
            scope = str(d.get("scope", "user"))
            self._watch_paused_by_escape = True
            if self._realtime is not None:
                await self._realtime.cancel_current(reason=f"nack:{scope}")
            await self.cursor_tasks.stop(reason=f"nack:{scope}")
            await self.runtime.stop_current(reason=f"nack:{scope}")
            await self._close_active_tasks("stopped", outcome="cancelled", reason=f"nack:{scope}")
            if scope == "escape":
                if self.live_on:
                    self.live_on = False
                    self.runtime.vad.reset()
                    await self.emit("live.state", on=False)
                await self.set_label("Paused")
            else:
                await self.set_label("Listening" if self.live_on else "Idle")
            return

        if etype in ("task.activate", "task.dismiss", "task.finish"):
            tid = str(d.get("task_id", ""))
            rec = self._tasks.get(tid)
            if not rec:
                return
            if etype == "task.activate":
                if rec.get("state") != "active":
                    prefix = f"M{rec['cursor_id'] + 1}: " if "cursor_id" in rec else ""
                    await self._start_task(prefix + rec["title"], source="task_reactivate")
            elif "cursor_id" in rec:
                await self.cursor_tasks.stop(tid, reason=etype)
            elif tid == self._active_task_id:
                await self.runtime.stop_current(reason=etype)
            return

    async def _maybe_trigger_screen_watch(
        self,
        meta: dict[str, Any],
        *,
        frame_override: ScreenFrame | None = None,
    ) -> None:
        """Unified visual trigger: streams fast live updates into active loops OR starts reactive inference when idle."""
        ag = self.runtime.cfg.agent
        watch_frame = frame_override or self.latest_app_frame
        if watch_frame is None:
            return

        explicit_ratio = meta.get("change_ratio")
        if isinstance(explicit_ratio, (int, float)):
            ratio = max(0.0, min(1.0, float(explicit_ratio)))
            if ratio <= 0.0:
                return
        else:
            changed_rect = meta.get("changed_rect")
            if not (isinstance(changed_rect, list) and len(changed_rect) == 4):
                return
            w = int(meta.get("width") or watch_frame.width or 0)
            h = int(meta.get("height") or watch_frame.height or 0)
            if w <= 0 or h <= 0:
                return
            cw, ch = max(0, int(changed_rect[2])), max(0, int(changed_rect[3]))
            ratio = (cw * ch) / float(w * h)
        now = time.monotonic()

        # Active task: stream changed live frames at fast cadence (~6.5 FPS) into `wait` wakeup
        # and slow-thinking background frame archival without throttling to idle's slower interval.
        if not self.runtime.is_idle or self.cursor_tasks.jobs:
            if ratio < ag.active_stream_min_change_ratio:
                return
            if (now - self._last_live_frame_push_at) < ag.active_stream_min_interval_s:
                return
            self._last_live_frame_push_at = now
            for job in self.cursor_tasks.jobs.values():
                if job.runtime:
                    job.runtime.push_live_stream_update(frame=watch_frame, change_ratio=ratio)
            if not self.runtime.is_idle:
                self.runtime.push_live_stream_update(frame=watch_frame, change_ratio=ratio)
            return

        # Idle proactive screen watch: keep quiet unless Live is ON and change exceeds idle threshold.
        if not ag.proactive_screen_watch or not self.live_on or self._watch_paused_by_escape:
            return
        if ag.watch_requires_request and not self.runtime._active_watch_items:
            return
        # Stream (re)connect baseline: the first frame of a capture stream (seq<=1, or a stream whose
        # seq jumped backwards after reconnect) always reports ~100% change against "no previous frame".
        # That is not a user-visible change, so never spend a proactive-watch LLM call on it.
        meta_seq = meta.get("seq")
        if type(meta_seq) is int:
            if meta_seq <= 1 or (self._watch_last_seq > 1 and meta_seq < self._watch_last_seq):
                self._watch_last_seq = meta_seq
                return
            self._watch_last_seq = meta_seq
        # Adaptive idle backoff: stay at full 0.6s/3% responsiveness whenever user recently spoke/typed
        # or live narration is active (`_consecutive_watch_noops < 3`). After 3 idle `noop`s during
        # normal browsing, throttle; after 4, switch to silent zero-LLM HistoryStore archiving so context
        # never bloats to 70K+ tokens while Computer Memory (`recall_history`) retains 100% app history.
        if self._consecutive_watch_noops >= 4:
            if ratio >= 0.18 and (now - self._last_bg_archive_at) >= 5.0:
                self._last_bg_archive_at = now
                compact = SkyDiveRuntime._downscale_frame(watch_frame, ag.watch_max_edge)
                self.runtime._frame_seq += 1
                archived = ScreenFrame(
                    jpeg_bytes=compact.jpeg_bytes,
                    width=compact.width,
                    height=compact.height,
                    seq=self.runtime._frame_seq,
                    ts=compact.ts,
                    display_id=compact.display_id,
                    front_app=compact.front_app,
                    front_window=compact.front_window,
                    regions=compact.regions,
                    mime_type=compact.mime_type,
                )
                try:
                    await asyncio.to_thread(self.runtime.history.save_frame, archived, label="background_observe")
                except OSError as exc:
                    # Idle archival is best effort: a full or unavailable history volume
                    # must not take down voice input and the control connection.
                    print(f"[WATCH] Could not archive background frame: {type(exc).__name__}", flush=True)
                    return
                self.runtime._latest_frame = archived
            return

        eff_min_ratio = max(ag.watch_min_change_ratio, 0.15) if self._consecutive_watch_noops >= 3 else ag.watch_min_change_ratio
        eff_min_interval = max(ag.watch_min_interval_s, 6.0) if self._consecutive_watch_noops >= 3 else ag.watch_min_interval_s
        if ratio < eff_min_ratio:
            return
        if (now - self._last_watch_at) < eff_min_interval:
            return

        # While user is speaking (ASR in flight), partial speech already carries live frames; avoid double-firing.
        if self.runtime.vad.in_speech or self._asr_in_flight > 0:
            return

        if self.runtime.last_action_finished_at > 0 and (now - self.runtime.last_action_finished_at) < ag.watch_post_action_cooldown_s:
            return

        seq_num = int(meta.get("seq") or self.latest_app_seq)
        self._last_watch_at = now
        print(f"[WATCH] Screen changed {ratio * 100:.1f}% (seq={seq_num}) -> fast check", flush=True)
        await self.runtime.submit_screen_watch(watch_frame, change_ratio=ratio, wait=False)

    @staticmethod
    def _estimate_frame_diff_rect(
        prev_gray: np.ndarray | None,
        jpeg_bytes: bytes,
    ) -> tuple[np.ndarray, list[int], int, int, float]:
        """Compute changed bounding rect `[x, y, w, h]` AND true changed tile ratio `0.0...1.0`
        on a 64x36 grayscale grid while masking out row 0 (menu bar clock) and the bottom-center
        Floating Companion Bar area so DragonDive's own reply popups never self-trigger.
        """
        gw, gh = 64, 36
        with Image.open(BytesIO(jpeg_bytes)) as im:
            fw, fh = im.size
            small = np.asarray(im.convert("L").resize((gw, gh), Image.Resampling.BILINEAR), dtype=np.int16)
        if prev_gray is None or prev_gray.shape != small.shape:
            return small, [0, 0, 0, 0], fw, fh, 0.0
        diff = np.abs(small - prev_gray)
        diff[0, :] = 0  # mask top menu-bar clock row
        # Mask bottom-center Floating Bar & popup zone (y >= 76%, 22% <= x <= 78%) against self-triggering
        y_cut = int(gh * 0.76)
        x_lo, x_hi = int(gw * 0.22), int(gw * 0.78)
        diff[y_cut:, x_lo:x_hi] = 0
        ys, xs = np.where(diff >= 15)
        if xs.size == 0:
            return small, [0, 0, 0, 0], fw, fh, 0.0
        true_ratio = float(xs.size) / float((gh - 1) * gw)
        sx = fw / float(gw)
        sy = fh / float(gh)
        rx = max(0, int(math.floor(int(xs.min()) * sx)))
        ry = max(0, int(math.floor(int(ys.min()) * sy)))
        rw = min(fw - rx, max(1, int(math.ceil((int(xs.max()) - int(xs.min()) + 1) * sx))))
        rh = min(fh - ry, max(1, int(math.ceil((int(ys.max()) - int(ys.min()) + 1) * sy))))
        return small, [rx, ry, rw, rh], fw, fh, true_ratio

    async def _local_screen_watch_loop(self) -> None:
        """Fallback macOS Quartz screen-change watcher when the Swift App's ScreenCaptureKit stream
        is inactive (e.g. ad-hoc rebuild TCC reset), keeping live video/screen narration 100% active.
        """
        max_edge = max(640, self.runtime.cfg.agent.watch_max_edge)
        quality = getattr(self.runtime.cfg.agent, "jpeg_quality", 55)
        while True:
            await asyncio.sleep(0.65)
            if not self.live_on or self.mode == "dry-run" or self.runtime.cfg.agent.dry_run:
                continue
            if (ag.watch_requires_request and self.runtime.is_idle and not self.cursor_tasks.jobs
                    and not self.runtime._active_watch_items):
                continue
            # Do not compete with slow-thinking frame recorder; only poll when idle or waiting in fast stream
            if not self.runtime.is_idle and not getattr(self.runtime, "_waiting_for_stream", False):
                continue
            # Sleep silently at 0% CPU whenever Swift ScreenCaptureKit is actively streaming frames
            if self._last_app_frame_at > 0 and (time.monotonic() - self._last_app_frame_at) < 2.2:
                self._local_watch_prev_gray = None
                continue
            try:
                self._local_watch_seq += 1
                seq = self._local_watch_seq
                frame = await asyncio.to_thread(
                    self._capture_local_target,
                    max_edge=max_edge,
                    jpeg_quality=quality,
                    seq=seq,
                )
                gray, rect, fw, fh, true_ratio = await asyncio.to_thread(
                    self._estimate_frame_diff_rect,
                    self._local_watch_prev_gray,
                    frame.jpeg_bytes,
                )
                self._local_watch_prev_gray = gray
                if true_ratio > 0.0:
                    await self._maybe_trigger_screen_watch(
                        {"seq": seq, "width": fw, "height": fh, "changed_rect": rect, "change_ratio": true_ratio},
                        frame_override=frame,
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                await asyncio.sleep(1.0)

    async def _prewarm_asr(self) -> None:
        try:
            await self.runtime.asr.prewarm()  # type: ignore[attr-defined]
        except Exception as exc:
            print(f"[ASR] Background prewarm warning: {exc}", flush=True)

    def _on_global_esc(self, is_double: bool) -> None:
        """Called on the asyncio loop when the user presses physical Esc on macOS."""
        busy = bool(self.cursor_tasks.jobs) or (not self.runtime.is_idle) or (self._asr_in_flight > 0)
        if not busy and not is_double:
            return
        print(f"[ESC] Physical {'double-' if is_double else ''}Esc detected -> stopping immediately", flush=True)
        asyncio.create_task(self._handle_global_esc(is_double))

    async def _handle_global_esc(self, is_double: bool) -> None:
        self._watch_paused_by_escape = True
        self._discard_pending_speech()
        if self._realtime is not None:
            await self._realtime.cancel_current(reason="user_esc")
        await self.cursor_tasks.stop(reason="user_esc")
        reason = "user_double_esc" if is_double else "user_esc"
        await self.runtime.stop_current(reason=reason)
        await self._close_active_tasks("stopped", outcome="cancelled", reason=reason)
        if is_double:
            if self.live_on:
                self.live_on = False
                self.runtime.vad.reset()
                await self.emit("live.state", on=False)
            await self.set_label("Paused")
        else:
            await self.set_label("Listening" if self.live_on else "Idle")

    async def run(self) -> None:
        await self.ws.accept()
        if not self.base_runtime.cfg.agent.dry_run and (
            sys.platform in ("darwin", "win32") or sys.platform.startswith("linux") or self._resolved_target() == "android"
        ):
            mon = GlobalEscMonitor(asyncio.get_running_loop(), self._on_global_esc)
            if mon.start():
                self._esc_monitor = mon
                print("[ESC] Global physical Esc monitor active (Esc=stop task, Esc×2=pause 24/7)", flush=True)
            self._local_watch_task = asyncio.create_task(self._local_screen_watch_loop())
        try:
            while True:
                msg = await self.ws.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                if msg.get("bytes") is not None:
                    await self.handle_binary(msg["bytes"])
                elif msg.get("text") is not None:
                    await self.handle_json(msg["text"])
        except WebSocketDisconnect:
            pass
        finally:
            if self._local_watch_task is not None:
                self._local_watch_task.cancel()
                await asyncio.gather(self._local_watch_task, return_exceptions=True)
                self._local_watch_task = None
            if self._esc_monitor is not None:
                self._esc_monitor.stop()
                self._esc_monitor = None
            self._following.clear()
            if self._follow_worker and not self._follow_worker.done():
                self._follow_worker.cancel()
                await asyncio.gather(self._follow_worker, return_exceptions=True)
            self._discard_pending_speech()
            if self._realtime is not None:
                await self._realtime.aclose()
                self._realtime = None
            await self.cursor_tasks.stop(reason="disconnect")
            await self.runtime.aclose()
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_result(None)
            self._pending.clear()
