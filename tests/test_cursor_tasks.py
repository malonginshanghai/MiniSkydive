"""No real capture, network, or OS input."""
import asyncio
import copy
import json

from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.api.cursor_tasks import assignments
from skydive_agent.api.skydive_session import SkydiveAppSession
from skydive_agent.audio.asr import MockASR
from skydive_agent.config import AppConfig, VADConfig
from skydive_agent.types import ActionCommand, ActionResult


def test_split_without_changing_dictation_or_dependencies():
    assert assignments("一号鼠标打开日历，二号鼠标打开计算器") == [(0, "打开日历"), (1, "打开计算器")]
    assert assignments("M2: 输入“内容；M1: 示例”；M3：打开备忘录") == [(1, "输入“内容；M1: 示例”"), (2, "打开备忘录")]
    assert assignments("分别计算12×5和30÷2") == [(None, "只回答，计算12×5"), (None, "只回答，计算30÷2")]
    assert len(assignments("同时打开日历，打开计算器")) == 2
    assert assignments("同时打开日历和计算器") == [(None, "打开日历"), (None, "打开计算器")]
    assert assignments("一号鼠标“示例”") == [(0, "“示例”")]
    assert not assignments("分别计算甲和乙的总和")
    for text in ("输入 M1: 打开日历；M2: 打开计算器", "分别计算销售额和支出，然后写入表格",
                 "先打开日历，然后预约会议", "请不要同时打开两个窗口", "同时打开文档，修改标题"):
        assert not assignments(text)


class ConcurrentModel:
    last_usage = {}
    last_ttft_ms = 0

    def __init__(self):
        self.entered = set()
        self.release = asyncio.Event()
        self.both = asyncio.Event()

    def for_session(self, sid):
        other = copy.copy(self)
        other.sid = sid
        return other

    async def stream_fast_action(self, messages):
        self.entered.add(self.sid)
        if len(self.entered) >= 2:
            self.both.set()
        await self.release.wait()
        yield 'say "测试完成"\ndone\n'


def session(tmp_path):
    cfg = AppConfig(vad=VADConfig(backend="energy"))
    cfg.context.runs_dir = str(tmp_path)
    cfg.agent.dry_run = True
    cfg.agent.multi_cursor_enabled = True
    cfg.agent.cursor_count = 3
    cfg.agent.reflect_mode = "fast"
    cfg.agent.workflow_cache_enabled = False
    cfg.agent.post_action_settle_ms = 0
    model = ConcurrentModel()
    base = SkyDiveRuntime(cfg, llm=model, asr=MockASR())
    s = SkydiveAppSession(None, base)
    events = []

    async def emit(kind, **data):
        events.append((kind, copy.deepcopy(data)))

    s.emit = emit
    return s, model, events


def test_independent_tasks_and_replies(tmp_path):
    async def run():
        s, model, events = session(tmp_path)
        await s._start_task("分别计算12×5和30÷2", source="voice")
        await asyncio.wait_for(model.both.wait(), 3)
        a, b = tuple(s.cursor_tasks.jobs.values())
        assert a.runtime.memory is not b.runtime.memory
        assert a.runtime.history.session_id != b.runtime.history.session_id
        await s._close_active_tasks()
        assert all(j.record["state"] == "active" for j in (a, b))
        await s._start_task("M1: 不应该抢占", source="text")
        assert s.cursor_tasks.jobs[0] is a
        model.release.set()
        await asyncio.gather(a.worker, b.worker)
        assert a.record["state"] == b.record["state"] == "done"
        assert not s.cursor_tasks.jobs
        assert {d["text"] for k, d in events if k == "say" and d["text"].startswith("M")} == {"M1 · 测试完成", "M2 · 测试完成"}
        assert all(not cur["task_id"] for cur in s.runtime.cursor_arbiter.snapshot()["cursors"])
    asyncio.run(run())


def test_stop_one_then_escape_all(tmp_path):
    async def run():
        s, model, events = session(tmp_path)
        await s.handle_json(json.dumps({"type":"input.text.append","data":{"text":"M1: 任务甲；M2: 任务乙"}}))
        await asyncio.wait_for(model.both.wait(), 3)
        a, b = tuple(s.cursor_tasks.jobs.values())
        await s.handle_json(json.dumps({"type":"task.dismiss","data":{"task_id":a.id}}))
        assert a.record["state"] == "stopped" and not b.worker.done()
        await s._handle_global_esc(False)
        assert b.record["state"] == "stopped" and not s.cursor_tasks.jobs
        assert not [d for k, d in events if k == "computer.commands"]
        await s._start_task("M1: 新任务", source="text")
        await s.cursor_tasks.stop()
        assert not s.cursor_tasks.jobs
    asyncio.run(run())


def test_pin_cursor_wait_for_focus_and_drop_stale_click(tmp_path):
    async def run():
        s, model, events = session(tmp_path)
        await s._start_task("M1: 甲；M2: 乙", source="text")
        await asyncio.wait_for(model.both.wait(), 3)
        a, b = tuple(s.cursor_tasks.jobs.values())
        seen = []

        async def inject(cmd, frame):
            seen.append((s.runtime.cursor_arbiter._active_cursor_id, cmd.verb))
            return ActionResult(command=cmd, ok=True)

        s._wire_executor.execute = inject
        click = lambda: ActionCommand(verb="click", args={"x": 2, "y": 4, "cursor_id": 2}, raw="click 2 4")
        assert (await a.execute(click(), None)).ok
        waiting = asyncio.create_task(b.execute(click(), None))
        await asyncio.sleep(0)
        assert b.record["stage"] == "等待桌面" and not waiting.done()
        assert (await a.execute(ActionCommand(verb="type", args={"text": "a"}, raw='type "a"'), None)).ok
        assert seen == [(0, "click"), (0, "type")]
        await s.cursor_tasks.stop(a.id)
        assert not (await asyncio.wait_for(waiting, 1)).ok
        assert (await b.execute(click(), None)).ok
        assert seen == [(0, "click"), (0, "type"), (1, "click")]
        await s.cursor_tasks.stop()
        assert not s.cursor_tasks.desktop.locked()
    asyncio.run(run())


def test_socket_auto_split_and_single_task_progress(tmp_path):
    from starlette.testclient import TestClient
    from skydive_agent.api.server import create_app

    s, model, _ = session(tmp_path)
    model.release.set()
    with TestClient(create_app(runtime=s.base_runtime)) as client:
        with client.websocket_connect("/v1/session") as ws:
            ws.send_json({"type": "session.create", "data": {"mode": "dry-run", "live": False}})
            for title, count in [("分别计算2+3和6+7", 2), ("只回答，计算3+5", 1)]:
                ws.send_json({"type": "input.text.append", "data": {"text": title}})
                active, finished = set(), set()
                while len(finished) < count:
                    event = ws.receive_json()
                    assert event["type"] not in {"error", "computer.commands"}
                    if event["type"] != "task.updated":
                        continue
                    data = event["data"]
                    if data["state"] == "active":
                        if data.get("step") == 1:
                            active.add(data["task_id"])
                    else:
                        assert data["state"] == "done"
                        finished.add(data["task_id"])
                assert active == finished
