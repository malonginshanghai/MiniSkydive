"""Small, explicit macOS operations independent of pointer and keyboard focus."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import os
from pathlib import Path
import re
import time

from ..context.strategy_store import StrategyStore
from ..types import ActionCommand
from .local_launch import launch_target, _BUNDLES


_FOLDERS = {"桌面": "Desktop", "下载": "Downloads", "文稿": "Documents", "文档": "Documents"}


@dataclass(frozen=True)
class NativeTask:
    kind: str
    name: str
    detail: str = ""

    @property
    def bundle(self):
        return _BUNDLES[self.name] if self.kind == "running" else "com.apple.finder"

    @classmethod
    def parse(cls, text):
        text = text.strip(" 。？！?!")
        m = re.fullmatch(r"(?:请|帮我|查看|查询|检查|看看|一下)*([\w .!+-]{1,48}?)(?:现在)?(?:是否正在运行|是否在运行|在运行吗|打开了吗|是否已打开)", text)
        if m and (app := launch_target("打开" + m[1])):
            return cls("running", app)
        m = re.fullmatch(r"(?:请|帮我|统计|看看|查看|检查|一下)*(桌面|下载|文稿|文档)(?:文件夹|目录)?(?:中|里|上)?(?:一共)?有多少(?:个)?(文件夹|文件)", text)
        if m:
            return cls("count", m[1], m[2])
        m = re.fullmatch(r"(?:请|帮我)*在(桌面|下载|文稿|文档)(?:文件夹|目录)?(?:中|里|上)?(?:新建|创建)(?:一个)?名为“([^”/:\x00-\x1f]{1,80})”的文件夹", text)
        if m and m[2].strip() == m[2] and not m[2].startswith("."):
            return cls("mkdir", m[1], m[2])
        return None

    def perform(self, home=None):
        if self.kind == "running":
            from AppKit import NSRunningApplication
            # Ask Launch Services for this bundle on each query. A cached
            # NSWorkspace list may lag on an asyncio worker without an AppKit run loop.
            running = any(not app.isTerminated() for app in
                          NSRunningApplication.runningApplicationsWithBundleIdentifier_(self.bundle))
            return True, f"{self.name} " + ("正在运行。" if running else "未运行。")
        root = (home or Path.home()) / _FOLDERS[self.name]
        if self.kind == "count":
            with os.scandir(root) as entries:
                check = os.DirEntry.is_dir if self.detail == "文件夹" else os.DirEntry.is_file
                n = sum(check(entry, follow_symlinks=False) for entry in entries if not entry.name.startswith("."))
            return True, f"{self.name}第一层有 {n} 个{self.detail}，不含隐藏项和链接。"
        if self.kind == "mkdir":
            path = root / self.detail
            try:
                path.mkdir(exist_ok=False)
            except FileExistsError:
                return False, "同名项目已存在，未覆盖。"
            if path.is_dir() and not path.is_symlink():
                return True, f"已在{self.name}新建文件夹“{self.detail}”。"
        return False, "无法确认结果。"


async def run_native(rt, goal, source, task):
    started = time.monotonic()
    try:
        rt._tasks_processed += 1
        await rt._emit("task.started", goal=goal, source=source)
        await rt._emit("task.objective", step=1, objective=goal[:40],
                       stage="新建并核对目录" if task.kind == "mkdir" else "正在读取本机状态")
        await rt._resume_event.wait()
        if rt._cancel_event.is_set():
            raise asyncio.CancelledError
        try:
            if task.kind == "mkdir":
                if not rt.native_drive or rt.cfg.agent.dry_run:
                    raise PermissionError
                # Never enqueue a write to run later on a worker after cancellation.
                ok, text = task.perform()
            else:
                ok, text = await asyncio.wait_for(asyncio.to_thread(task.perform), 4)
        except (OSError, ImportError):
            ok, text = False, "无法访问本机应用或目录，请检查权限。"
        await rt._resume_event.wait()
        await rt.executor.execute(ActionCommand("say", {"text": text}, f'say "{text}"'), None)
        rt.memory.append_user(goal, frame=None, tag="native")
        rt.memory.append_assistant(text, tag="native_result")
        ms = round((time.monotonic() - started)*1000, 1)
        rt.history._append_event("desktop_check", step=1, method="native", observed=ok, check_ms=ms)
        await asyncio.to_thread(StrategyStore(rt.history.runs_root).update, task.bundle, "native", ok, ms)
        report = dict(status="completed" if ok else "paused", goal=goal, total_steps=1, local=True)
        await rt._emit("task.completed", **report)
        return report
    except Exception as exc:
        await rt._emit("error", stage="native", message=type(exc).__name__, goal=goal)
        return dict(status="error", goal=goal, total_steps=1, local=True)
    finally:
        rt._state, rt._current_goal = "idle", None
        rt.last_action_finished_at = time.monotonic()
