"""Local evidence for one-action-at-a-time desktop planning."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass

import numpy as np
from PIL import Image

from ..types import ActionCommand, ScreenFrame


def ordered_steps(goal: str) -> list[str]:
    # Never split quoted text, dictation, conditionals or a negated request.
    if re.search(r'[“”「」"『』]|输入|写入|翻译|发送|不要|别|禁止|如果|除非|否则', goal):
        return []
    pieces = re.split(r'[，,。；;]\s*(?:然后|接着|再|最后)|然后|接着|之后再|最后再|'
                      r'再(?=打开|选择|选中|点击|切换|添加|创建|生成|导出|保存|复制|粘贴)', goal)
    parts = [p.strip(' ，,。；;') for p in pieces]
    return parts if 2 <= len(parts) <= 8 and all(parts) else []


def same_context(a: ScreenFrame, b: ScreenFrame) -> bool:
    return ((a.width, a.height, a.display_id) == (b.width, b.height, b.display_id)
            and (not a.front_app or a.front_app == b.front_app)
            and (not a.front_window or a.front_window == b.front_window))


def same_window(a: ScreenFrame, b: ScreenFrame) -> bool:
    """May re-plan after a move, but never reuse coordinates across the move."""
    if not a.front_window or not b.front_window or a.front_app != b.front_app or a.display_id != b.display_id:
        return False
    old, new = a.front_window.split(":", 2), b.front_window.split(":", 2)
    return len(old) == len(new) == 3 and old[:2] == new[:2] and all(n.isdigit() for n in old[:2])


def location_hint(error: str, frame: ScreenFrame, coord_space: str) -> str:
    match = re.fullmatch(r"target_label_mismatch:hint=([0-9]{1,5}),([0-9]{1,5})", error)
    if not match:
        return ""
    x, y = map(int, match.groups())
    if max(x, y) >= 10000:
        return ""
    w, h = (frame.width, frame.height) if coord_space == "pixel" else (1000, 1000)
    return (f" One nearby control matched the label at ({min(w-1, round(x*w/10000))},"
            f"{min(h-1, round(y*h/10000))}). Verify it visually and keep the exact target label.")


def input_guard(before: ScreenFrame, now: ScreenFrame, cmd: ActionCommand, coord_space: str) -> str | None:
    """Local check against the most recent frame, including both ends of a drag."""
    if before.front_app and now.front_app != before.front_app:
        return "foreground_changed"
    if before.front_window and now.front_window != before.front_window:
        return "window_changed"
    if before.display_id is not None and now.display_id != before.display_id:
        return "display_changed"
    if (before.width, before.height) != (now.width, now.height):
        return "display_changed"
    if cmd.verb == "drag":
        checks = [ActionCommand("click", {"x": cmd.args["x"+n], "y": cmd.args["y"+n]}, "")
                  for n in ("1", "2")]
    else:
        checks = [cmd]
    w, h = (before.width, before.height) if coord_space == "pixel" else (1001, 1001)
    for check in checks:
        if "x" in check.args and not (0 <= check.args["x"] < w and 0 <= check.args["y"] < h):
            return "target_outside_frame"
        if compare(before, now, check, coord_space).target_changed:
            return "target_changed"
    return None


def unchanged_hit(before: ScreenFrame, after: ScreenFrame, cmd: ActionCommand, coord_space: str) -> bool:
    """A toolbar may expand beneath an unchanged tab. Test the hit itself,
    separately from the larger region used to detect the result of an action.
    """
    if not same_context(before, after):
        return False
    if before.jpeg_bytes == after.jpeg_bytes:
        return True
    w, h = (before.width, before.height) if coord_space == "pixel" else (1000, 1000)

    def patch(frame):
        with Image.open(io.BytesIO(frame.jpeg_bytes)) as im:
            x, y = round(cmd.args["x"] * im.width / w), round(cmd.args["y"] * im.height / h)
            return np.asarray(im.crop((x-5, y-5, x+6, y+6)).convert("RGB"), dtype=np.int16)

    try:
        return bool((np.abs(patch(before)-patch(after)).max(2) > 42).sum() < 12)
    except (ValueError, OSError, ZeroDivisionError):
        return True


def same_target(a: ActionCommand, b: ActionCommand) -> bool:
    # Switching cursor or click type does not make a failed target new.
    clicks = {"click", "right_click", "double_click"}
    if a.verb in clicks and b.verb in clicks:
        return all(abs(a.args[k]-b.args[k]) <= 6 for k in ("x", "y"))
    return repeated(a, b)


def repeated(a: ActionCommand | None, b: ActionCommand) -> bool:
    if not a or a.verb != b.verb:
        return False
    if b.verb in ("click", "right_click", "double_click"):
        return all(abs(a.args[k]-b.args[k]) <= 5 for k in ("x", "y"))
    if b.verb in ("type", "press", "hotkey", "open_app", "open_url", "drag", "scroll"):
        return all(a.args.get(k) == v for k, v in b.args.items() if k not in ("cursor_id", "task_id"))
    return False


@dataclass(frozen=True)
class Evidence:
    changed: bool
    summary: str
    target_changed: bool = False


def compare(before: ScreenFrame, after: ScreenFrame, cmd: ActionCommand, coord_space: str) -> Evidence:
    """Measure coherent changes, including small focus rings near a click."""
    if before.front_app and after.front_app and before.front_app != after.front_app:
        return Evidence(True, "Foreground application changed. Recheck focus before continuing.", True)
    if before.front_window and before.front_window != after.front_window:
        return Evidence(True, "Window changed or moved. Locate the target again.", True)
    if (before.width, before.height) != (after.width, after.height) or (
            before.display_id and after.display_id and before.display_id != after.display_id):
        return Evidence(True, "Screen geometry changed. Re-locate all controls.", True)
    unchanged = Evidence(False, "No clear visual change. Check focus or wait for loading. Do not repeat the input.")
    if before.jpeg_bytes == after.jpeg_bytes:
        return unchanged
    target = None
    if "x" in cmd.args and "y" in cmd.args:
        w, h = (before.width, before.height) if coord_space == "pixel" else (1000, 1000)
        if w > 0 and h > 0:
            target = (cmd.args["x"]/w, cmd.args["y"]/h)
    try:
        def sample(frame):
            with Image.open(io.BytesIO(frame.jpeg_bytes)) as im:
                rgb = im.convert("RGB")
                detail = None
                if target:
                    x, y = round(target[0]*rgb.width), round(target[1]*rgb.height)
                    detail = np.asarray(rgb.crop((x-24, y-24, x+24, y+24)), dtype=np.int16)
                return np.asarray(rgb.resize((384, 240), Image.Resampling.BILINEAR), dtype=np.int16), detail
        first, detail_before = sample(before)
        second, detail_after = sample(after)
        delta = np.abs(first-second).max(2)
    except (ValueError, OSError):
        return Evidence(False, "Cannot compare captures. Verify visually before proceeding.", True)
    # Suppress isolated JPEG noise, but retain a small selection highlight.
    changed = delta > 24
    changed[:5, 300:] = False  # clock
    local = False
    if target:
        x, y = int(target[0]*384), int(target[1]*240)
        local = bool(changed[max(0, y-9):y+10, max(0, x-9):x+10].sum() >= 8)
        if not local:
            # A small toggle can disappear in the overview. Inspect the native
            # crop before declaring no response. Ignore isolated JPEG speckle.
            strong = np.abs(detail_before-detail_after).max(2) > 42
            if strong.sum() >= 12:
                patches = np.lib.stride_tricks.sliding_window_view(strong, (6, 6))
                local = bool((patches.sum(axis=(-2, -1)) >= 12).any())
    cells = changed.reshape(30, 8, 48, 8).sum((1, 3)) >= 6
    rows, cols = np.where(cells)
    if not local and len(rows) < 2:
        return unchanged
    if not len(rows):
        return Evidence(True, "Small visual change near target. Verify focus.", local)
    # Region hints are for locating feedback only. Never click the centroid.
    region = ("upper", "middle", "lower")[int(np.median(rows))//10] + "-" + (
        "left", "centre", "right")[int(np.median(cols))//16]
    hint = "wide area" if len(rows) > 350 else region
    if local:
        hint += ", including target"
    elif target and len(rows) <= 350:
        hint += ", away from target. Check for an intended side effect before continuing"
    return Evidence(True, f"Change in {hint}. Verify the intended result before continuing.", local or len(rows) > 350)

