"""Verifiable objectives and bounded recovery for native desktop tasks."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import io
import re

import numpy as np
from PIL import Image

from ..types import ActionCommand, ActionResult, ScreenFrame
from .desktop_observation import _CLICKABLE, coordinates, label_key, resolve_activation
from .local_launch import _BUNDLES, launch_target
from .screen_steps import ordered_steps, same_context


def _named(frame, label):
    return [r for r in frame.regions if r.source == "ax" and r.role in _CLICKABLE
            and label_key(label) == label_key(r.label)] if frame else []


def target_center(cmd, frame, space):
    if not frame or not {"x", "y"} <= cmd.args.keys():
        return None
    w, h = (frame.width, frame.height) if space == "pixel" else (1000, 1000)
    x, y = cmd.args["x"] / w, cmd.args["y"] / h
    return (x, y) if 0 <= x < 1 and 0 <= y < 1 else None


def bind_hit(cmd: ActionCommand, frame: ScreenFrame, space: str) -> ActionCommand | None:
    """Only bind within a single live control. Never snap across an edge or trust OCR as AX."""
    if cmd.verb != "click" or cmd.args.get("target_label") or cmd.args.get("tile_click"):
        return cmd
    point = target_center(cmd, frame, space)
    if not point or not frame.front_window:
        return cmd
    x, y = point
    hits = [r for r in frame.regions if r.source == "ax" and r.role in _CLICKABLE
            and 2 * abs(10000*x-r.x) < r.width and 2 * abs(10000*y-r.y) < r.height]
    if not hits:
        return cmd
    if len(hits) != 1 or not hits[0].enabled:
        return None
    hit = hits[0]
    if hit.width > 3500 or hit.height > 2000:
        return cmd
    cx, cy = coordinates(frame, hit, space)
    return replace(cmd, args=dict(cmd.args, x=cx, y=cy, target_label=hit.label))


@dataclass(frozen=True)
class Objective:
    text: str
    kind: str = "review"
    value: str = ""
    checked: bool | None = None

    @classmethod
    def parse(cls, text):
        if app := launch_target(text):
            return cls(text, "app", _BUNDLES[app])
        phrase = text.strip(" 。！!")
        match = re.fullmatch(r'(?:请|你|帮我|现在)*(点击|单击|点一下|勾选|取消勾选)\s*(?:“([^”]+)”|「([^」]+)」|"([^"]+)"|([\w .+-]{1,40}))', phrase)
        if match:
            label = next(v for v in match.groups()[1:] if v)
            return cls(text, "control", label, {"勾选": True, "取消勾选": False}.get(match[1]))
        literal = re.fullmatch(r'(?:请|帮我)*(?:输入|键入)(?:“([^”]+)”|「([^」]+)」|"([^"]+)")', phrase)
        if literal:
            return cls(text, "input", next(v for v in literal.groups() if v))
        return cls(text)


@dataclass
class Checklist:
    items: list[Objective]
    index: int = 0
    observed_index: int = -1

    @classmethod
    def build(cls, goal, enabled=True):
        return cls([Objective.parse(t) for t in (ordered_steps(goal) or [goal])] if enabled else [])

    @property
    def current(self):
        return self.items[self.index] if self.index < len(self.items) else None

    @property
    def pending(self):
        return bool(self.current and (len(self.items) > 1 or self.current.kind != "review"))

    @property
    def missing_action(self):
        return bool(self.current and self.current.kind == "review" and self.observed_index != self.index and
                    re.search(r"^(?:请|帮我|现在|你|把|给我|先)*(?:新建|创建|删除|打开|勾选|填写|输入|写入|录入|"
                              r"修改|调整|点击|粘贴|保存|导出|切换|移动|关闭|设置|添加|插入|复制)", self.current.text))

    def description(self):
        if not self.current:
            return "已核实全部目标" if self.items else ""
        name = "核对输入内容" if self.current.kind == "input" else self.current.text[:44]
        return f"目标 {self.index+1}/{len(self.items)} · {name}"

    def propose(self, frame, space):
        obj = self.current
        if obj and obj.kind == "app" and frame and frame.front_app:
            name = launch_target(obj.text)
            if name and obj.value != frame.front_app:
                return ActionCommand("open_app", {"text": name}, f'open_app "{name}"')
        if not obj or obj.kind != "control" or not frame:
            return None
        matches = _named(frame, obj.value)
        if len(matches) != 1 or not matches[0].enabled:
            return None
        if obj.checked is not None and matches[0].checked != (not obj.checked):
            return None
        return resolve_activation(ActionCommand("activate", {"text": obj.value}, f'activate "{obj.value}"'), frame, space)

    def allowed(self, cmd, frame, space="pixel"):
        obj = self.current
        if not obj:
            return True
        if obj.kind == "control" and cmd.verb in ("type", "press", "hotkey", "drag", "open_url", "open_app"):
            return False
        if obj.kind == "input" and cmd.verb == "type":
            return cmd.args.get("text") == obj.value
        if obj.kind == "app" and cmd.verb == "open_app":
            return _BUNDLES.get(launch_target("打开" + cmd.args.get("text", ""))) == obj.value
        if obj.kind == "control" and cmd.verb in ("click", "double_click", "right_click"):
            if cmd.verb != "click" or cmd.args.get("button", "left") != "left":
                return False
            matches = _named(frame, obj.value)
            if obj.checked is None and not matches and not cmd.args.get("target_label"):
                # Require two independent signals for custom views. OCR cannot
                # authorize a click, only corroborate the planner's own point.
                hits = [r for r in frame.regions if r.source == "ocr" and label_key(r.label) == label_key(obj.value)]
                point = target_center(cmd, frame, space)
                if len(hits) != 1 or not point:
                    return False
                hit = hits[0]
                return (0 < hit.width < 3500 and 0 < hit.height < 1500
                        and 2*abs(point[0]*10000-hit.x) < hit.width
                        and 2*abs(point[1]*10000-hit.y) < hit.height)
            if label_key(cmd.args.get("target_label", "")) != label_key(obj.value):
                return False
            return len(matches) == 1 and matches[0].enabled and (
                obj.checked is None or matches[0].checked is (not obj.checked))
        return True

    def satisfied(self, frame):
        obj = self.current
        if obj and obj.kind == "app":
            return frame.front_app == obj.value
        if obj and obj.checked is not None:
            matches = _named(frame, obj.value)
            return len(matches) == 1 and matches[0].checked is obj.checked
        return False

    def observe(self, before: ScreenFrame, after: ScreenFrame, result: ActionResult, progressed: bool, space="pixel"):
        obj = self.current
        if not obj or not result.ok or result.simulated or after.ts <= before.ts:
            return False
        cmd = result.command
        if obj.kind == "control":
            ok = cmd.verb == "click" and self.allowed(cmd, before, space) and (
                self.satisfied(after) and same_context(before, after) if obj.checked is not None else progressed)
        elif obj.kind == "app":
            ok = self.satisfied(after)
        elif obj.kind == "input":
            ok = cmd.verb == "type" and self.allowed(cmd, before) and result.input_verified
        else:
            if (progressed or result.input_verified) and cmd.verb not in ("move", "wait", "scroll"):
                self.observed_index = self.index
            # Open-ended objectives require the planner to check the outcome.
            return False
        if ok:
            self.index += 1
        return ok


@dataclass
class Recovery:
    attempts: int = 0
    seen: set = field(default_factory=set)

    def allow(self, frame, reason):
        # A timer, a different model wording or pointer motion isn't new evidence.
        key = (frame.front_app, frame.front_window, tuple(sorted(
            (r.role, r.label, r.enabled, r.selected, str(r.checked)) for r in frame.regions)))
        novel = key not in self.seen
        self.seen.add(key)
        limit = 4 if reason in ("target_changed", "window_changed", "desktop_reassigned", "stalled") else 3
        if self.attempts >= limit or (self.attempts >= 2 and not novel):
            return False
        self.attempts += 1
        return True


def icon_hint(before, after, cmd, space):
    """Unique, local, high-contrast patch match. Only return a planning hint, never an action."""
    point = target_center(cmd, before, space)
    if not point or not same_context(before, after) or cmd.verb != "click":
        return ""
    w, h = before.width, before.height
    x, y = round(point[0]*w), round(point[1]*h)
    if min(x, y, w-x, h-y) < 13:
        return ""
    l, t, r, b = max(0, x-64), max(0, y-64), min(w, x+64), min(h, y+64)
    try:
        with Image.open(io.BytesIO(before.jpeg_bytes)) as old, Image.open(io.BytesIO(after.jpeg_bytes)) as new:
            a = np.asarray(old.crop((x-12, y-12, x+12, y+12)).convert("L"), dtype=np.float32)
            search = np.asarray(new.crop((l, t, r, b)).convert("L"), dtype=np.float32)
    except (OSError, ValueError):
        return ""
    if a.std() < 28:
        return ""
    patches = np.lib.stride_tricks.sliding_window_view(search, a.shape)
    scores = np.abs(patches-a).mean(axis=(-2, -1))
    j, i = np.unravel_index(scores.argmin(), scores.shape)
    best = scores[j, i]
    scores[max(0, j-8):j+9, max(0, i-8):i+9] = np.inf
    nx, ny = l+i+12, t+j+12
    if best > 10 or scores.min() < best+10 or max(abs(nx-x), abs(ny-y)) < 5:
        return ""
    if space != "pixel":
        nx, ny = round(nx*1000/w), round(ny*1000/h)
    return f" Similar icon near ({nx},{ny}); check identity on the new screen."
