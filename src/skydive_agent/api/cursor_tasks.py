"""Independent per-cursor goals on one desktop and one WebSocket."""
from __future__ import annotations

import asyncio
import copy
import re
import uuid
from typing import TYPE_CHECKING, Any

from ..agent.intent import is_stop_request, voice_clarification
from ..agent.native_tasks import NativeTask
from ..agent.runtime import SkyDiveRuntime, _OVERLAY_VERBS
from ..context.history_store import HistoryStore
from ..types import ActionCommand, ActionResult, EngineEvent, ScreenFrame

if TYPE_CHECKING:
    from .skydive_session import SkydiveAppSession

_DIGITS = "零一二三四五六七八九"
_TARGET = re.compile(
    r"(?:^|[；;，,。\n])\s*(?:@?M(\d{1,2})\s*[:：]|(?:让|请)?([一二三四五六七八九\d])号鼠标[，,：:\s]*)", re.I
)
_DEPENDS = re.compile(r"然后|之后|接着|再把|最后|先|结果|前面|上一步|汇总|合并|如果|不要|别再|禁止|不用|完成后|并将|并把")
_READ = re.compile(r"(?:请|帮我)?分别(计算|算一下|统计|分析|解释|说明|比较一下各自的)(.+)")
_STAGE = {"task.started": "分析中", "reflection.started": "核对结果", "history.recalling": "查找记录",
          "bash.started": "运行工具", "bash.result": "工具已返回，等待下一步判断",
          "action.deferred": "更新画面", "reflection.json": "规划下一步"}
_VERB = {"wait": "等待响应", "say": "正在回复", "type": "正在输入", "click": "正在点击",
         "open_app": "打开应用", "open_url": "打开网页", "done": "核对结果"}


def progress(event: EngineEvent) -> dict[str, Any]:
    if event.type == "task.objective":
        return {k: event.data[k] for k in ("objective", "step", "stage") if k in event.data}
    stage = event.data.get("stage") if event.type == "tiles.progress" else _STAGE.get(event.type)
    if event.type == "action.deferred":
        stage = {"uncertain_delivery": "检查操作是否已送达，防止重复执行",
                 "objective_mismatch": "目标不符，正在核对控件",
                 "native_query": "读取本机状态",
                 "await_model": "等待 DeepSeek 规划下一步",
                 "live_change": "画面有变化，正在检查目标",
                 "replan": "暂停操作，重新截图并检查前几步",
                 "target_label_mismatch": "控件名称或状态不符，重新定位",
                 "window_changed": "窗口已变化，正在确认是否为原窗口",
                 "target_outside_screenshot": "目标超出画面，重新定位",
                 "target_outside_frame": "目标超出画面，重新定位",
                 "target_changed": "目标已变化，重新定位",
                 "missing_focus_frame": "重新确认当前窗口",
                 "screen_changed": "画面已变化，更新操作计划",
                 "capture_result": "查看操作后的画面",
                 "effect_verified": "已核实界面结果，准备下一步",
                 "desktop_reassigned": "已拿到桌面控制权，重新定位目标",
                 "plan_next": "正在根据当前画面规划下一步",
                 "control_not_unique": "控件未能唯一定位，重新查看",
                 "expected_ui_already_visible": "核对目标是否已经出现",
                 "retry_input": "输入内容不完整，正在重新生成",
                 "choose_alternative": "已排除原位置，寻找下一步",
                 "tool_screen": "工具已返回，正在截取当前画面"}.get(event.data.get("reason"), stage)
    if event.type == "action.emit":
        stage = _VERB.get(event.data.get("verb"), "执行中")
    if not stage:
        return {}
    update: dict[str, Any] = {"stage": stage}
    if isinstance(event.data.get("step"), int):
        update["step"] = event.data["step"]
    return update


def assignments(text: str) -> list[tuple[int | None, str]]:
    """Only split explicit addresses, or clearly independent requests. Never split dictation."""
    if not _TARGET.match(text) and re.search(r'[“”「」『』"‘’]', text):
        return []
    # Mask quoted payloads without changing the offsets used for slicing.
    masked = re.sub(r'“[^”]*”|「[^」]*」|"[^"]*"|『[^』]*』', lambda m: "_" * len(m[0]), text)
    marks = list(_TARGET.finditer(masked))
    if marks and marks[0].start() == 0:
        result = []
        for i, mark in enumerate(marks):
            n = mark[1] or mark[2]
            end = marks[i+1].start() if i+1 < len(marks) else len(text)
            result.append(((int(n) if n.isdigit() else _DIGITS.index(n)) - 1, text[mark.end():end].strip()))
        return result
    if _DEPENDS.search(text) or re.search(r"之后|再|并且|并在|接下来|依次|顺序|前者|后者|两者|对比|之间|之差|总和", text):
        return []
    running = re.fullmatch(r"(?:请|帮我|分别|同时|检查|查看|查询)*([\w .+、和与-]+?)是否(?:正在|在)运行[。？?]?", text)
    if running:
        queries = [f"{name.strip()}是否在运行" for name in re.split(r"、|以及|和|与", running[1])]
        if 2 <= len(queries) <= 4 and all(NativeTask.parse(q) for q in queries):
            return [(None, q) for q in queries]
    apps = re.fullmatch(r"(?:请|帮我)?(?:同时|分别|并行)(?:打开|启动)([^，,。；;]+)[。]?", text)
    if apps:
        names = re.split(r"、|以及|和|与", apps[1])
        if len(names) >= 2 and all(re.fullmatch(r"[\w .+-]{1,32}", name.strip()) for name in names):
            return [(None, f"打开{name.strip()}") for name in names]
    match = _READ.fullmatch(text.strip("。？！!? "))
    if match and not re.search(r"写入|填写|保存|输入|发送|添加|修改|删除|打开|下载|制作|生成|[，,；;。]", match[2]):
        parts = re.split(r"、|以及|和|与", match[2])
        if len(parts) >= 2 and all(p.strip() for p in parts):
            return [(None, f"只回答，{match[1]}{p.strip()}") for p in parts]
    if re.match(r"^(?:请|帮我)?(?:并行|同时)(?:执行|处理)?[：:\s]*", text):
        body = re.sub(r"^(?:请|帮我)?(?:并行|同时)(?:执行|处理)?[：:\s]*", "", text)
        parts = re.split(r"[；;，,。]\s*|同时", body.strip("。"))
        if len(parts) >= 2 and all(re.match(r"^(?:打开|启动|查找|查看|查询|计算|分析|解释|统计|检查|总结)", p) for p in parts):
            return [(None, p) for p in parts]
    return []


class CursorTasks:
    def __init__(self, session: SkydiveAppSession):
        self.session = session
        self.jobs: dict[int, CursorJob] = {}
        self.desktop = asyncio.Lock()
        self.generation = 0
        self.paused = False
        self.held = False

    def pause(self, paused: bool) -> None:
        self.paused = paused
        for job in self.jobs.values():
            if job.runtime:
                job.runtime.set_soft_pause(paused or self.held)

    async def stop(self, tid: str | None = None, reason: str = "user_stop") -> None:
        if tid is None:
            self.held = self.paused = False
        jobs = [j for j in self.jobs.values() if tid is None or j.id == tid]
        for j in jobs:
            j.worker.cancel()
        await asyncio.gather(*(j.worker for j in jobs), return_exceptions=True)
        for j in jobs:
            await j.finish("cancelled", reason)

    async def dispatch(self, text: str, source: str) -> bool:
        s = self.session
        arb = s.runtime.cursor_arbiter
        parts = assignments(text)
        explicit = bool(parts and parts[0][0] is not None)
        count = len(arb._cursors) if arb.enabled else 1
        if not parts and not self.jobs:
            return False
        if not explicit and not self.jobs and (count < 2 or len(parts) > count or s._realtime_active()):
            return False
        if s._realtime_active():
            await s.emit("say", text="实时语音模式暂不支持分配鼠标，请使用普通模型。")
            return True
        if not parts:
            parts = [(None, text)]
        if s.runtime._state in ("watching", "early_acting"):
            await s.runtime.stop_current(reason="superseded_by_new_input")
        busy = set(self.jobs)
        if not s.runtime.is_idle or s._active_task_id:
            busy.add(0)
        planned: list[tuple[int, str]] = []
        for cid, goal in parts:
            if cid is None:
                cid = next((i for i in range(count) if i not in busy), None)
            if not goal or (source == "voice" and voice_clarification(goal)):
                await s.emit("say", text=voice_clarification(goal) or "请补充鼠标要执行的任务。")
                return True
            if cid is not None and is_stop_request(goal) and len(parts) == 1:
                if cid in self.jobs:
                    await self.stop(self.jobs[cid].id)
                elif cid == 0 and s._active_task_id:
                    await s.runtime.stop_current(reason="user_stop")
                else:
                    await s.emit("say", text="该鼠标没有运行中的任务。")
                return True
            if cid is None or cid in busy or not 0 <= cid < count or is_stop_request(goal):
                await s.emit("say", text="未分配新任务。请选择空闲且不重复的鼠标，或先停止已有任务。")
                return True
            busy.add(cid)
            planned.append((cid, goal))
        # Reserve the whole group before yielding. A second input cannot overwrite it.
        for cid, goal in planned:
            job = CursorJob(self, cid, goal, source)
            self.jobs[cid] = job
            arb.bind_task(cid, job.id)
            s._tasks[job.id] = job.record
            job.worker = asyncio.create_task(job.run())
        return True


class CursorJob:
    def __init__(self, group: CursorTasks, cid: int, goal: str, source: str):
        self.group, self.cid, self.goal, self.source = group, cid, goal, source
        self.session = group.session
        self.id = "m_" + uuid.uuid4().hex[:16]
        self.record = dict(task_id=self.id, cursor_id=cid, title=goal, state="active", stage="分析中", notes=[])
        self.runtime: SkyDiveRuntime | None = None
        self.worker: asyncio.Task[None]
        self.owns_desktop = False
        self.generation = group.generation
        self.primary_busy = not self.session.runtime.is_idle or group.desktop.locked()

    async def update(self, **fields: Any) -> None:
        self.record.update(fields)
        await self.session.emit("task.updated", **self.record)

    async def on_event(self, ev: EngineEvent) -> None:
        fields = progress(ev)
        if fields and not self.group.held:
            await self.update(**fields)
        elif ev.type == "error":
            self.record["notes"].append(str(ev.data.get("message", "执行失败"))[:180])

    async def execute(self, cmd: ActionCommand, frame: ScreenFrame | None) -> ActionResult:
        """Pin every action to this cursor. Never wait for focus in the arbiter's drain loop."""
        s = self.session
        if cmd.verb == "say":
            reply = str(cmd.args.get("text", "")).strip()
            if reply:
                self.record["notes"].append(reply)
                await s.emit("say", text=f"M{self.cid + 1} · {reply}")
            return ActionResult(command=cmd, ok=True)
        if cmd.verb in ("done", "noop", "escalate", "wait"):
            return ActionResult(command=cmd, ok=True)
        if cmd.verb in _OVERLAY_VERBS:
            if cmd.verb == "caption":
                self.record["notes"].append(cmd.args.get("text", ""))
            return await s._wire_executor.execute_overlay(cmd, frame, record_note=False)
        if cmd.verb in ("mouse_down", "mouse_up"):
            return ActionResult(command=cmd, ok=False, error="Use one atomic drag instead of separate down/up")
        if not self.owns_desktop:
            waited = self.group.desktop.locked() or not s.runtime.is_idle
            if waited:
                await self.update(stage="等待桌面")
            await self.group.desktop.acquire()
            self.owns_desktop = True
            primary = s.runtime._active_task
            if primary and not primary.done():
                await asyncio.wait([primary])
            stale = waited or self.primary_busy or self.generation != self.group.generation
            self.group.generation += 1
            if stale and cmd.verb not in ("open_app", "open_url"):
                # Fail the entire old burst. The existing reflection loop pulls a fresh
                # screenshot before deciding the next step. Never use stale coordinates.
                await self.update(stage="重新确认画面")
                return ActionResult(command=cmd, ok=False, error="desktop_reassigned")
        arb = s.runtime.cursor_arbiter
        if self.cid >= len(arb._cursors) or (self.cid and not arb.enabled):
            return ActionResult(command=cmd, ok=False, error="Cursor no longer available")
        assert self.runtime
        await self.runtime._resume_event.wait()
        stage = _VERB.get(cmd.verb, "执行中")
        if stage != self.record.get("stage"):
            await self.update(stage=stage)
        cmd.args["cursor_id"] = self.cid
        return await arb.submit(self.cid, cmd.verb, cmd.args, executor=s._wire_executor,
                                frame=frame, raw=cmd.raw, task_id=self.id)

    async def run(self) -> None:
        s = self.session
        outcome, reason = "error", ""
        try:
            await self.update()
            cfg = copy.deepcopy(s.runtime.cfg)
            cfg.agent.multi_cursor_enabled = False  # local loop is serial, shared arbiter handles injection
            cfg.agent.workflow_cache_enabled = False
            cfg.agent.allow_slow_bash = False
            cfg.context.persistent_desktop_memory = False
            cfg.vad.backend = "energy"  # microphone stays with the parent
            llm = s.runtime.llm
            self.runtime = SkyDiveRuntime(
                cfg, llm=llm.for_session(self.id) if hasattr(llm, "for_session") else llm,
                asr=s.runtime.asr, executor=self,
                history=HistoryStore(cfg.context.runs_dir, session_id=self.id),
                frame_provider=s._provide_latest_frame, fresh_frame_provider=s._capture_fresh_frame,
            )
            self.runtime.native_front_check = s.runtime.native_front_check
            self.runtime.native_observation = s.runtime.native_observation
            self.runtime.native_drive = s.runtime.native_drive
            self.runtime.native_fields = s.runtime.native_fields
            self.runtime.on_event(self.on_event)
            await self.runtime.submit_text(self.goal, source=self.source, wait=False)
            self.runtime.set_soft_pause(self.group.paused or self.group.held)
            result = await self.runtime._active_task
            outcome = result["status"]
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            reason = type(exc).__name__
        finally:
            if self.owns_desktop:
                self.group.desktop.release()
            if self.runtime:
                await self.runtime.aclose()
        await self.finish(outcome, reason)

    async def finish(self, outcome: str, reason: str) -> None:
        if self.group.jobs.get(self.cid) is not self:
            return
        del self.group.jobs[self.cid]
        arb = self.session.runtime.cursor_arbiter
        if arb.cursor_for(self.cid).task_id == self.id:
            arb.release_task(self.cid)
        if reason == "disconnect":
            return
        state = "done" if outcome == "completed" else "stopped"
        await self.update(state=state, outcome=outcome, reason=reason)
        await self.session.emit("task.outcome", task_id=self.id, state=state, outcome=outcome, reason=reason)
        if not self.group.jobs and self.session.runtime.is_idle:
            await self.session.set_label("Listening" if self.session.live_on else "Idle")
