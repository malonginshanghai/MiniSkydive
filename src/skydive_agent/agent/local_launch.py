"""Exact macOS launch requests. Verify the active bundle on a fresh native capture."""
from __future__ import annotations

import asyncio
import inspect
import logging
import re
import time
from typing import TYPE_CHECKING

from ..actions.executor import resolve_app_name
from ..types import ActionCommand

if TYPE_CHECKING:
    from .runtime import SkyDiveRuntime


_BUNDLES = {
    "Calendar": "com.apple.iCal", "Notes": "com.apple.Notes", "Calculator": "com.apple.calculator",
    "Finder": "com.apple.finder", "Safari": "com.apple.Safari", "Preview": "com.apple.Preview",
    "System Settings": "com.apple.systempreferences", "Mail": "com.apple.mail",
    "Terminal": "com.apple.Terminal", "Messages": "com.apple.MobileSMS",
    "Google Chrome": "com.google.Chrome", "Visual Studio Code": "com.microsoft.VSCode",
    "Microsoft Word": "com.microsoft.Word", "Microsoft Excel": "com.microsoft.Excel",
    "Microsoft PowerPoint": "com.microsoft.Powerpoint", "WeChat": "com.tencent.xinWeChat",
    "Mahjong !!": "com.macosx.1bsyl.mahjong",
}
_NAMES = {name.lower(): name for name in _BUNDLES}
_NAMES.update({"excel": "Microsoft Excel", "word": "Microsoft Word", "powerpoint": "Microsoft PowerPoint",
               "麻将": "Mahjong !!", "mahjong": "Mahjong !!"})


def launch_target(goal: str) -> str | None:
    match = re.fullmatch(r"(?:请|你|帮我|给我|现在)*(?:打开|启动|切换到|open\s+)\s*(.+?)(?:一下|吧)?[。！!]*",
                         goal.strip(), re.I)
    if not match:
        return None
    literal = match[1].strip()
    if re.search(r"""["'“”「」]""", literal):
        return None
    return _NAMES.get(literal.lower()) or _NAMES.get(resolve_app_name(literal).lower())


async def launch(rt: SkyDiveRuntime, goal: str, source: str, name: str) -> dict:
    """Use the normal cursor/focus arbiter and never re-open after an uncertain result."""
    try:
        rt._tasks_processed += 1
        await rt._emit("task.started", goal=goal, source=source)
        cmd = ActionCommand("open_app", {"text": name}, f'open_app "{name}"')
        await rt._emit("action.emit", step=1, raw=cmd.raw, verb=cmd.verb, args=cmd.args)
        await rt._resume_event.wait()
        if rt._cancel_event.is_set():
            raise asyncio.CancelledError
        result = await rt.executor.execute(cmd, None)
        await rt._emit("action.result", step=1, **result.to_dict())
        rt.history.log_actions(1, cmd.raw, [result])
        status = "paused"
        if result.ok and not result.simulated:
            await rt._emit("action.deferred", step=1, reason="confirm_front_app")
            for delay in (0, .18, .45, .8):
                await asyncio.sleep(delay)
                start = time.time()
                frame = rt._fresh_frame_provider(rt._frame_seq+1)
                if inspect.isawaitable(frame):
                    frame = await asyncio.wait_for(frame, 1.5)
                if frame and frame.ts >= start and frame.front_app == _BUNDLES[name]:
                    status = "completed"
                    break
        text = f"已打开 {name}。" if status == "completed" else f"未确认 {name} 在前台，已停止重复打开。"
        await rt.executor.execute(ActionCommand("say", {"text": text}, f'say "{text}"'), None)
        rt.memory.append_user(goal, frame=None, tag="local_launch")
        rt.memory.append_assistant(text, tag="local_launch_result")
        report = dict(status=status, goal=goal, total_steps=1, local=True)
        await rt._emit("task.completed", **report)
        return report
    except Exception:
        logging.getLogger(__name__).exception("Native app confirmation failed")
        await rt._emit("error", stage="launch", message=f"无法确认 {name} 的前台状态。")
        await rt._emit("task.completed", status="error", goal=goal, total_steps=1)
        return dict(status="error", goal=goal, total_steps=1, local=True)
    finally:
        rt.last_action_finished_at = time.monotonic()
        rt._state = "idle"
        rt._current_goal = None

