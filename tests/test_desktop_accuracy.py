"""Regression cases from desktop voice / spreadsheet use. No live input or external API."""
import asyncio
import io
import json
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from skydive_agent.actions.executor import CallbackExecutor
from skydive_agent.actions.parser import parse_action_line
from skydive_agent.agent.intent import answer_only, is_stop_request, voice_clarification
from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.agent.workflow_cache import WorkflowCache
from skydive_agent.api.skydive_session import SkydiveAppSession, translate_command_to_skydive
from skydive_agent.audio.asr import ASREvent, MockASR
from skydive_agent.audio.asr_correction import correct_asr_text
from skydive_agent.audio.asr_lexicon import get_lexicon
from skydive_agent.audio.vad import EnergyVAD, SileroVAD
from skydive_agent.config import AppConfig, VADConfig
from skydive_agent.llm.client import LLMCallResult
from skydive_agent.types import ActionResult, ScreenFrame


@pytest.mark.parametrize(("heard", "wanted"), [
    ("数据需要分裂显示。", "数据需要分列显示"),
    ("在比例添加部门", "在B列添加部门"),
    ("在抵劣添加工资", "在D列添加工资"),
    ("空白工作铺", "空白工作簿"),
    ("强量占比用百分比1写显示", "销量占比用百分比显示"),
    ("中签不要有空行", "中间不要有空行"),
    ("文件加密", "文件加密"),
    ("输入“单机 工作薄 分裂显示”", "输入“单机 工作薄 分裂显示”"),
    ("按分店显示销量", "按分店显示销量"),
    ("细胞分裂显示异常", "细胞分裂显示异常"),
    ("修改工作布局", "修改工作布局"),
])
def test_mandarin_repairs(heard, wanted):
    assert correct_asr_text(heard) == wanted


def test_status_checks_and_commands():
    for question in ("不要删除文件", "你修改完成了吗？", "你看看你做的对不对", "每个类别的占比是多少？", "怎么没有反应呢？", "只检查，不要操作"):
        assert answer_only(question)
    for action in ("帮我打开Excel好吗？", "给我做个饼图", "按分店显示", "输入“怎么没有反应呢？”", "做完了吗，帮我打开表格"):
        assert not answer_only(action)
    for stop in ("停一下！", "请马上停止操作", "先别动", "stop", "停止当前任务"):
        assert is_stop_request(stop)
    for other in ("不要停止", "输入停止", "停止录制", "暂停音乐", "点击停止按钮"):
        assert not is_stop_request(other)


@pytest.mark.parametrize("silero", [True, False])
def test_vad_keeps_only_bounded_audio_before_onset(silero):
    cfg = VADConfig(pre_roll_ms=64, start_ms=64, speech_dbfs=-30)
    vad = SileroVAD(cfg, prob_fn=lambda w: float(w == loud)) if silero else EnergyVAD(cfg)
    loud = b"\x00\x20" * 512
    quiet = b"\x10\x00" * 512
    for _ in range(40):
        assert not vad.feed(quiet)
    assert not vad.feed(loud)
    assert vad.feed(loud)[0].pcm == quiet * 2 + loud * 2
    assert vad.flush()[0].pcm == quiet * 2 + loud * 2
    vad.feed(loud)
    assert vad.feed(loud)[0].pcm == loud * 2


class Script:
    last_ttft_ms = 0
    last_usage = {}

    def __init__(self, *turns):
        self.turns = iter(turns)
        self.reflections = 0

    async def stream_fast_action(self, messages):
        for line in next(self.turns).splitlines():
            yield line + "\n"

    async def reflect_low_thinking(self, messages):
        self.reflections += 1
        return LLMCallResult(content=json.dumps(dict(
            task_completed=False, should_continue=False, next_action_plan="",
        )), elapsed_ms=1)


def runtime(tmp_path, llm, calls, *, stale=False, fail_click=False):
    cfg = AppConfig(vad=VADConfig(backend="energy"))
    cfg.context.runs_dir = str(tmp_path)
    cfg.asr.lexicon_path = str(tmp_path / "names.json")
    cfg.agent.dry_run = False
    cfg.agent.multi_cursor_enabled = True
    cfg.agent.cursor_count = 4
    cfg.agent.cursor_scheduler = "round_robin"
    cfg.agent.reflect_mode = "fast"
    cfg.agent.post_action_settle_ms = cfg.agent.post_action_fresh_timeout_ms = 0
    buf = io.BytesIO()
    Image.new("RGB", (320, 180)).save(buf, format="JPEG")

    def frame(seq):
        kw = {"ts": 1.0} if stale else {}
        return ScreenFrame(buf.getvalue(), 320, 180, seq=seq, **kw)

    async def execute(cmd, fr):
        await asyncio.sleep(0)
        calls.append(cmd.raw)
        if fail_click and cmd.verb == "click":
            return ActionResult(command=cmd, ok=False, error="no focus")
        return ActionResult(command=cmd)

    return SkyDiveRuntime(cfg, llm=llm, executor=CallbackExecutor(execute),
                          asr=MockASR(), frame_provider=frame)


def test_read_only_rejects_whole_burst_and_skips_replay(tmp_path):
    llm = Script('click 118 13\ntype "wrong"\nsay "成功了"\ndone', 'say "还没有"\ndone "回答完毕"')
    calls = []
    rt = runtime(tmp_path, llm, calls)
    rt._try_replay_workflow = AsyncMock()
    asyncio.run(rt.submit_text("你修改完成了吗？", source="voice"))
    assert len(calls) == 1 and "未执行操作" in calls[0]
    asyncio.run(rt.submit_text("怎么没有反应呢？", source="voice"))
    assert calls[1:] == ['say "还没有"', 'done "回答完毕"']
    rt._try_replay_workflow.assert_not_awaited()
    assert not llm.reflections


@pytest.mark.parametrize("prefix", ["", "@M1 "])
def test_failure_blocks_dependent_input(tmp_path, prefix):
    calls = []
    llm = Script(f'{prefix}click 100 100\n{prefix}type "wrong"\n{prefix}press return\ndone "OK"')
    rt = runtime(tmp_path, llm, calls, fail_click=True)
    result = asyncio.run(rt.submit_text("填写表格"))
    assert result["status"] == "paused"
    assert calls == [prefix + "click 100 100"]
    assert llm.reflections == 1
    assert not rt._workflow_cache.entries()


def test_stale_frame_cannot_skip_verification(tmp_path):
    llm = Script("click 20 20", 'done "OK"')
    rt = runtime(tmp_path, llm, [], stale=True)
    assert asyncio.run(rt.submit_text("选择单元格"))["status"] == "paused"
    assert llm.reflections == 1


def test_inflight_transcript_cannot_override_newer_request_or_learn(tmp_path):
    async def check():
        session = SkydiveAppSession(None, runtime(tmp_path, Script(), []))
        session.emit = AsyncMock()
        session._start_task = AsyncMock()
        slow, started = asyncio.Event(), asyncio.Event()

        async def transcribe(pcm, rate):
            if pcm == b"old":
                started.set()
                await slow.wait()
                return ASREvent("发消息给商总，桑树的桑")
            return ASREvent("数据需要分裂显示")

        session.runtime.asr.transcribe = transcribe
        session._spawn_asr_job(b"old")
        await started.wait()
        old, = session._asr_tasks
        session._spawn_asr_job(b"new")
        await asyncio.gather(*(session._asr_tasks - {old}))
        slow.set()
        await old
        session._start_task.assert_awaited_once_with("数据需要分列显示", source="voice")
        assert not get_lexicon(session.runtime.cfg.asr.lexicon_path).terms()

    asyncio.run(check())


def test_spoken_stop_is_local_and_keeps_listening(tmp_path):
    async def check():
        session = SkydiveAppSession(None, runtime(tmp_path, Script(), []))
        session.emit = AsyncMock()
        session.runtime.asr = MockASR("请停止操作")
        session.runtime.submit_text = AsyncMock()
        session._spawn_asr_job(b"pcm")
        await asyncio.gather(*session._asr_tasks)
        session.runtime.submit_text.assert_not_awaited()
        assert session._watch_paused_by_escape and session.live_on
        assert session.runtime.is_idle and session._asr_in_flight == 0
        session.emit.assert_any_await("say", text="已停止当前任务。")

    asyncio.run(check())


def test_wire_sends_one_tsv_block_and_rejects_offscreen_targets(tmp_path):
    frame = ScreenFrame(b"", 320, 180)
    cmd = parse_action_line(r'type "产品\t销量\n苹果\t12"')
    line, _ = translate_command_to_skydive(cmd, frame)
    assert json.loads(line[5:]) == "产品\t销量\n苹果\t12"
    session = SkydiveAppSession(None, runtime(tmp_path, Script(), []))
    session.emit = AsyncMock()
    for raw in ("click -1 40", "click 320 40", "drag 20 30 50 180"):
        result = asyncio.run(session._wire_executor.execute(parse_action_line(raw), frame))
        assert not result.ok and result.error == "target_outside_screenshot"
    session.emit.assert_not_awaited()


def test_long_workflow_is_never_truncated(tmp_path):
    cache = WorkflowCache(tmp_path / "cache.json", max_actions=1)
    jpeg = io.BytesIO()
    Image.new("RGB", (50, 50)).save(jpeg, format="JPEG")
    actions = [{"verb": "click"}, {"verb": "type"}]
    assert cache.record("填写表格", actions, jpeg.getvalue(), jpeg.getvalue()) is None
    assert not cache.entries()


def test_ambiguous_branch_vs_columns_asks_before_acting(tmp_path):
    async def check():
        session = SkydiveAppSession(None, runtime(tmp_path, Script(), []))
        session.emit = AsyncMock()
        session.runtime.submit_text = AsyncMock()
        await session._start_task("要分店显示", source="voice")
        session.runtime.submit_text.assert_not_awaited()
        session.emit.assert_any_await("say", text=voice_clarification("要分店显示"))
        assert not voice_clarification("按分店显示")
        assert not voice_clarification("分列显示")

    asyncio.run(check())


def test_cancel_drops_queued_keystrokes(tmp_path):
    async def check():
        entered, release = asyncio.Event(), asyncio.Event()
        dispatched = []
        rt = runtime(tmp_path, Script('@M1 click 10 20\n@M1 type "wrong"\n@M1 press return'), [])

        async def execute(cmd, frame):
            dispatched.append(cmd.verb)
            entered.set()
            await release.wait()
            return ActionResult(command=cmd)

        rt.executor.inner = CallbackExecutor(execute)
        await rt.submit_text("填写表格", wait=False)
        await asyncio.wait_for(entered.wait(), 1)
        await rt.stop_current()
        release.set()
        for _ in range(10):
            await asyncio.sleep(0)
        assert dispatched == ["click"]
        assert not rt.cursor_arbiter._draining

    asyncio.run(check())


def test_partial_cannot_learn_personal_names(tmp_path):
    from skydive_agent.audio.asr import LocalSenseVoiceASR, transcribe_for_session

    async def check():
        cfg = AppConfig().asr
        cfg.lexicon_path = str(tmp_path / "lexicon.json")
        asr = LocalSenseVoiceASR(cfg, auto_download=False)
        asr._transcribe_sync = lambda pcm, rate: "给商总发消息，桑树的桑"
        ev = await transcribe_for_session(asr, b"partial", 16000)
        assert "桑树的桑" in ev.text
        lex = get_lexicon(cfg.lexicon_path)
        assert not lex.terms()
        assert correct_asr_text(ev.text, lexicon=lex) == "给桑总发消息"
        assert lex.terms() == ["桑总"]

    asyncio.run(check())


def test_wire_click_preserves_capture_identity_and_sends_one_move(tmp_path):
    async def run():
        rt = runtime(tmp_path, Script(), [])
        s = SkydiveAppSession(None, rt)
        s.emit = AsyncMock()
        s.request_cmd = AsyncMock(return_value={"ok": True})
        s.client_capabilities = {"virtual_cursor"}
        s.display_id = 8
        s.latest_app_frame = ScreenFrame(b"x", 1600, 900, display_id=8)
        s.runtime.cursor_arbiter._on_cursor_move = AsyncMock()
        cmd = parse_action_line('click 400 225 target="插入图表"')
        frame = ScreenFrame(b"x", 800, 450, display_id=8)
        result = await s.runtime.executor.execute(cmd, frame)
        assert result.ok
        item = s.request_cmd.await_args.args[1]
        assert item["line"] == "click 800 450"
        assert item["target_label"] == "插入图表"
        assert (item["frame_width"], item["frame_height"]) == (1600, 900)
        assert item["target"]["display"] == 8
        assert sum(c.args[0] == "cursor.move" for c in s.emit.await_args_list) == 1
        s.runtime.cursor_arbiter._on_cursor_move.assert_not_called()
        s.display_id = 9
        assert not (await s.runtime.executor.execute(cmd, frame)).ok
        s.request_cmd.assert_awaited_once()
        assert s.runtime._annotate_pointer_marker(frame, [result]) == (frame, None)
    asyncio.run(run())


def test_wait_after_menu_click_requires_new_frame_before_next_click(tmp_path):
    calls = []
    rt = runtime(tmp_path, Script('click 10 10\nwait 50\nclick 90 90\ntype "wrong"', 'done "OK"'), calls)
    asyncio.run(rt.submit_text("打开菜单"))
    assert calls == ["click 10 10", 'done "OK"']


def test_failed_tool_not_repeated(tmp_path, monkeypatch):
    from skydive_agent.actions.bash_tool import BashExecResult
    class Retry(Script):
        async def reflect_low_thinking(self, messages):
            return LLMCallResult(content=json.dumps(dict(
                task_completed=False, should_continue=True, next_action_plan="run_bash echo test",
            )), elapsed_ms=1)

    tool = AsyncMock(return_value=BashExecResult("echo test", 1, "", "syntax error", 1))
    monkeypatch.setattr("skydive_agent.agent.runtime.run_safe_bash", tool)
    calls = []
    rt = runtime(tmp_path, Retry('escalate "tool"', 'escalate "tool"'), calls)
    rt.cfg.agent.allow_slow_bash = True
    result = asyncio.run(rt.submit_text("创建图表"))
    tool.assert_awaited_once()
    assert result["status"] == "paused"
    assert "暂停" in calls[-1]


def test_unchanged_screen_stops_repeated_gestures_despite_wait_variation(tmp_path):
    class Retry(Script):
        async def reflect_low_thinking(self, messages):
            return LLMCallResult(content=json.dumps(dict(
                task_completed=False, should_continue=True, next_action_plan="Try another approach",
            )), elapsed_ms=1)
    calls = []
    rt = runtime(tmp_path, Retry(*(f'click 10 20\npress return\nwait {ms}' for ms in (50, 60, 70))), calls)
    result = asyncio.run(rt.submit_text("创建图表"))
    assert result["status"] == "paused"
    assert "暂停" in calls[-1]


def test_verified_desktop_one_effect_per_frame_even_for_multi_cursor(tmp_path):
    class Inspect(Script):
        snapshots = []

        async def stream_fast_action(self, messages):
            self.snapshots.append(str(messages[-1]))
            async for delta in super().stream_fast_action(messages):
                yield delta

    llm = Inspect('@M1 click 10 10\n@M2 click 90 90\ntype "wrong"\nsay "完成"\ndone',
                  'click 190 120\npress return', 'done "ok"')
    calls = []
    rt = runtime(tmp_path, llm, calls)
    rt.cfg.agent.verify_each_action = True
    rt.sync_target_prompt()
    result = asyncio.run(rt.submit_text("打开菜单，然后选择导出"))
    assert result["status"] == "completed"
    assert calls == ["@M1 click 10 10", "click 190 120", 'done "ok"']
    assert "Ordered objectives" in llm.snapshots[0]
    assert "No clear visual change" in llm.snapshots[1]
    assert "wrong" not in llm.snapshots[1]
    assert rt._frame_seq == 3
    assert "Multi-action bursts" not in rt.memory.system_prompt


def test_verified_desktop_stops_on_stale_or_repeated_input(tmp_path):
    for stale in (True, False):
        calls = []
        rt = runtime(tmp_path, Script('click 10 10', '@M2 click 12 9'), calls, stale=stale)
        rt.cfg.agent.verify_each_action = True
        result = asyncio.run(rt.submit_text("操作菜单"))
        assert result["status"] == "paused"
        assert calls[0] == "click 10 10"
        assert len(calls) == 2 and calls[-1].startswith("say ")


def test_local_screen_delta_and_ordered_goals():
    from skydive_agent.agent.screen_steps import compare, ordered_steps
    from skydive_agent.types import ActionCommand, ScreenFrame
    def capture(change):
        im = Image.new("RGB", (768, 480), "black")
        if change:
            im.paste("white", (94, 96, 116, 104))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return ScreenFrame(buf.getvalue(), 768, 480)
    cmd = ActionCommand("click", {"x": 100, "y": 100}, "click 100 100")
    assert compare(capture(False), capture(True), cmd, "pixel").target_changed
    assert not compare(capture(True), capture(True), cmd, "pixel").changed
    assert ordered_steps("打开表格，然后选中数据，最后创建图表") == ["打开表格", "选中数据", "创建图表"]
    assert not ordered_steps("输入“打开表格，然后选中数据”")
    assert not ordered_steps("如果看得到，再点击保存")


def test_local_second_look_detects_a_delayed_menu(tmp_path):
    from skydive_agent.types import ScreenFrame

    calls = []
    model = Script('click 20 20', 'done "confirmed"')
    rt = runtime(tmp_path, model, calls)
    rt.cfg.agent.verify_each_action = True
    rt.sync_target_prompt()
    frames = iter(("white", "white", "black"))

    async def pull(seq):
        buf = io.BytesIO()
        Image.new("RGB", (320, 180), next(frames)).save(buf, "PNG")
        return ScreenFrame(buf.getvalue(), 320, 180, seq=seq)

    rt._fresh_frame_provider = AsyncMock(side_effect=pull)
    result = asyncio.run(rt.submit_text("打开工具菜单"))
    assert result["status"] == "completed"
    assert rt._fresh_frame_provider.await_count == 3
    assert calls == ["click 20 20", 'done "confirmed"']
    assert "Change in wide area" in str(rt.memory.messages())


def test_exact_launch_requests_and_bundle_confirmation(tmp_path):
    from skydive_agent.agent.local_launch import launch_target

    assert launch_target("请帮我打开日历。") == "Calendar"
    assert launch_target("打开 Excel") == "Microsoft Excel"
    for phrase in ("不要打开日历", "输入打开日历", "打开日历然后创建会议", "打开日历了吗？"):
        assert launch_target(phrase) is None

    async def run():
        calls = []
        rt = runtime(tmp_path, Script(), calls)
        rt.native_front_check = True
        bundles = iter(["com.apple.Notes", "com.apple.iCal"])

        async def pull(seq):
            return ScreenFrame(b"captured", 320, 180, seq=seq, front_app=next(bundles))
        rt._fresh_frame_provider = AsyncMock(side_effect=pull)
        result = await rt.submit_text("打开日历")
        assert result["local"] and result["status"] == "completed"
        assert rt._fresh_frame_provider.await_count == 2
        assert calls == ['open_app "Calendar"', 'say "已打开 Calendar。"']
    asyncio.run(run())


def test_focus_guard_keeps_keyboard_input_out_of_another_app(tmp_path):
    async def run():
        s = SkydiveAppSession(None, runtime(tmp_path, Script(), []))
        s.mode = "drive"
        s.emit = AsyncMock()
        s.latest_app_frame = ScreenFrame(b"", 320, 180, front_app="com.apple.Mail")
        s.request_cmd = AsyncMock(return_value={"ok": False, "error": "foreground_changed"})
        frame = ScreenFrame(b"", 320, 180, front_app="com.apple.Notes")
        result = await s._wire_executor.execute(parse_action_line('type "hello"'), frame)
        assert not result.ok and result.error == "foreground_changed"
        assert s.request_cmd.await_args.args[1]["expected_app"] == "com.apple.Notes"
    asyncio.run(run())


def test_repeated_click_cycle_with_screen_return_is_blocked(tmp_path):
    async def run():
        calls = []
        llm = Script("click 100 100", "click 150 100", "@M3 click 103 99")
        rt = runtime(tmp_path, llm, calls)
        rt.cfg.agent.verify_each_action = True
        colours = iter(("white", "black", "white"))

        async def pull(seq):
            buf = io.BytesIO()
            Image.new("RGB", (320, 180), next(colours)).save(buf, "PNG")
            return ScreenFrame(buf.getvalue(), 320, 180, seq=seq)
        rt._fresh_frame_provider = pull
        result = await rt.submit_text("选择两个目标")
        assert result["status"] == "paused"
        assert calls[:2] == ["click 100 100", "click 150 100"]
        assert len(calls) == 3 and "来回点击" in calls[2]
    asyncio.run(run())



@pytest.mark.parametrize("alternative", ["click 240 110", "@M4 double_click 101 101"])
def test_cycle_recaptures_replans_and_enforces_exclusions(tmp_path, alternative):
    class Planner(Script):
        async def reflect_low_thinking(self, messages):
            self.reflections += 1
            last = str(messages[-1])
            assert "Excluded targets" in last and "Post-action screenshot seq=4" in last
            assert "click 150 100" in last and "click 100 100" in last
            return LLMCallResult(content=json.dumps(dict(
                task_completed=False, should_continue=True, next_action_plan=alternative,
            )), elapsed_ms=1)

    async def run():
        calls = []
        llm = Planner("click 100 100", "click 150 100", "click 101 100", alternative, 'done "ok"')
        rt = runtime(tmp_path, llm, calls)
        rt.cfg.agent.verify_each_action = True
        colours = iter(("white", "black", "white", "red", "green"))

        async def pull(seq):
            buf = io.BytesIO()
            Image.new("RGB", (320, 180), next(colours)).save(buf, "PNG")
            return ScreenFrame(buf.getvalue(), 320, 180, seq=seq)
        rt._fresh_frame_provider = pull
        result = await rt.submit_text("选择两个目标")
        assert llm.reflections == 1
        assert calls[:2] == ["click 100 100", "click 150 100"]
        if alternative.startswith("click"):
            assert result["status"] == "completed"
            assert calls[2:] == [alternative, 'done "ok"']
        else:
            assert result["status"] == "paused"
            assert len(calls) == 3 and "无效目标" in calls[2]
    asyncio.run(run())


def test_uncertain_plan_must_stop_on_foreground_switch(tmp_path):
    calls = []
    llm = Script("noop")
    rt = runtime(tmp_path, llm, calls)
    rt.cfg.agent.verify_each_action = True
    provider = rt._frame_provider

    async def pull(seq):
        image = provider(seq)
        return ScreenFrame(image.jpeg_bytes, image.width, image.height,
                           front_app="one" if seq == 1 else "two")
    rt._fresh_frame_provider = pull
    result = asyncio.run(rt.submit_text("选择两个目标"))
    assert result["status"] == "paused" and llm.reflections == 0
    assert calls[0] == "noop" and len(calls) == 2 and "原窗口" in calls[1]


def test_native_click_loop_rechecks_screen_without_tools(tmp_path):
    async def run():
        calls = []
        llm = Script("click 100 100", "click 150 100", "click 101 100", "click 240 110", 'done "ok"')
        rt = runtime(tmp_path, llm, calls)
        rt.cfg.agent.verify_each_action = True
        rt.native_front_check = True
        colours = iter(("white", "black", "white", "red", "green"))

        async def pull(seq):
            buf = io.BytesIO()
            Image.new("RGB", (320, 180), next(colours)).save(buf, "PNG")
            return ScreenFrame(buf.getvalue(), 320, 180, seq=seq, front_app="test")
        rt._fresh_frame_provider = pull
        result = await rt.submit_text("选择两个目标")
        assert result["status"] == "completed" and llm.reflections == 0
        assert calls == ["click 100 100", "click 150 100", "click 240 110", 'done "ok"']
        assert rt._frame_seq == 5
    asyncio.run(run())


def test_native_gui_after_tool_uses_new_screen_once(tmp_path, monkeypatch):
    from skydive_agent.actions.bash_tool import BashExecResult

    class Inspect(Script):
        async def reflect_low_thinking(self, messages):
            self.reflections += 1
            return LLMCallResult(content=json.dumps(dict(
                task_completed=False, should_continue=True, next_action_plan="run_bash echo test",
            )), elapsed_ms=1)

        async def stream_fast_action(self, messages):
            if self.reflections:
                assert "screen_result" in str(messages[-1])
                assert "image_url" in str(messages[-1])
            async for delta in super().stream_fast_action(messages):
                yield delta

    mock_tool = AsyncMock(return_value=BashExecResult("echo test", 0, "screen_result", "", 2))
    monkeypatch.setattr("skydive_agent.agent.runtime.run_safe_bash", mock_tool)
    calls = []
    llm = Inspect("click 23 43", 'done "ok"')
    rt = runtime(tmp_path, llm, calls)
    rt.native_front_check = True
    rt.cfg.agent.verify_each_action = rt.cfg.agent.allow_slow_bash = True
    rt.cfg.agent.fast_burst_max_steps = 1
    rt._fresh_frame_provider = rt._frame_provider
    result = asyncio.run(rt.submit_text("更新当前窗口"))
    assert result["status"] == "completed" and llm.reflections == 1
    mock_tool.assert_awaited_once()
    assert rt._frame_seq == 4 and calls == ["click 23 43", 'done "ok"']


def test_small_click_feedback_survives_overview_and_rejects_noise():
    from skydive_agent.agent.screen_steps import compare

    def capture(box):
        image = Image.new("RGB", (1920, 1080), "white")
        if box:
            image.paste("black", box)
        buf = io.BytesIO()
        image.save(buf, "PNG")
        return ScreenFrame(buf.getvalue(), *image.size)

    before = capture(None)
    check = capture((958, 536, 962, 540))
    speck = capture((958, 536, 959, 537))
    timer = capture((50, 100, 150, 150))
    for space, command in [("pixel", "click 960 540"), ("normalized", "click 500 500")]:
        cmd = parse_action_line(command)
        assert compare(before, check, cmd, space).target_changed
        assert not compare(before, speck, cmd, space).changed
        elsewhere = compare(before, timer, cmd, space)
        assert elsewhere.changed and not elsewhere.target_changed


def test_unrelated_notification_cannot_authorize_a_repeat(tmp_path):
    calls = []
    rt = runtime(tmp_path, Script("click 100 100", "click 100 100", 'done "ok"'), calls)
    rt.native_front_check = rt.cfg.agent.verify_each_action = True

    def pull(seq):
        image = Image.new("RGB", (320, 180), "white")
        image.paste("black", (220+seq*8, 40, 240+seq*8, 60))
        buf = io.BytesIO()
        image.save(buf, "PNG")
        return ScreenFrame(buf.getvalue(), 320, 180, seq=seq, front_app="test")

    rt._fresh_frame_provider = pull
    asyncio.run(rt.submit_text("选择目标"))
    assert calls.count("click 100 100") == 1
    assert rt._frame_seq == 3


def test_mac_escape_tags_and_physical_stop():
    import re
    from pathlib import Path
    from skydive_agent.actions.esc_monitor import GlobalEscMonitor, SYNTHETIC_EVENT_TAG

    # Cross-language contract: the production Swift emitter must agree with
    # the Python event tap, even if either component is built separately.
    source = Path(__file__).resolve().parents[1] / "app/Sources/DragonDiveKit/Core/DragonDiveTypes.swift"
    swift_tag = int(re.search(r"syntheticEventTag: Int64 = (0x[\dA-Fa-f_]+)", source.read_text())[1], 16)
    assert swift_tag == SYNTHETIC_EVENT_TAG

    async def run():
        presses = []
        mon = GlobalEscMonitor(asyncio.get_running_loop(), presses.append)
        mon._key_down(53, swift_tag, False)
        mon._key_down(53, 0x05C7D1FE, False)
        mon._key_down(0, 0, False)
        await asyncio.sleep(0)
        assert not presses
        mon._key_down(53, 0, False)
        mon._key_down(53, 0, True)
        mon._key_down(53, swift_tag, False)
        mon._key_down(53, 0, False)
        await asyncio.sleep(0)
        assert presses == [False, True]
        mon.stop()
    asyncio.run(run())


def test_incomplete_table_does_not_execute_or_commit_following_keys(tmp_path):
    from skydive_agent.actions.parser import LineActionParser

    partial = r'type "日期\t产品\n2026-12-07\t薯'
    for line in [partial, "@M3 " + partial, r'type "tail\"']:
        assert parse_action_line(line) is None
        parser = LineActionParser()
        assert not parser.feed(line + "\npress ESC\ndone\n")
        assert not parser.flush() and parser.incomplete_input
    assert parse_action_line('say "unfinished').verb == "say"
    complete = r'type "日期\t产品\n2026-12-07\t薯片"'
    calls = []
    llm = Script(partial + "\npress ESCAPE", complete, 'done "已核对"')
    rt = runtime(tmp_path, llm, calls)
    rt.cfg.agent.verify_each_action = True
    report = asyncio.run(rt.submit_text("把销售数据重新录进去"))
    assert report["status"] == "completed"
    assert calls == [complete, 'done "已核对"']
    assert parse_action_line(calls[0]).args["text"] == "日期\t产品\n2026-12-07\t薯片"
    assert llm.reflections == 0


def test_output_limit_never_dispatches_a_truncated_tail(tmp_path):
    class Truncated(Script):
        async def stream_fast_action(self, messages):
            self.last_finish_reason = "length"
            yield "type partial"

    calls = []
    rt = runtime(tmp_path, Truncated(), calls)
    report = asyncio.run(rt.submit_text("填写测试数据"))
    assert report["status"] == "paused" and report["total_steps"] == 2
    assert len(calls) == 1 and calls[0].startswith("say ") and "不完整" in calls[0]

def desktop_capture(seq=1, *, app="com.apple.Safari", window="22:1:0,0,320,180", changed=None):
    image = Image.new("RGB", (320, 180), "white")
    if changed:
        image.paste("black", changed)
    buf = io.BytesIO()
    image.save(buf, "PNG")
    return ScreenFrame(buf.getvalue(), 320, 180, seq=seq, display_id=7, front_app=app, front_window=window)


@pytest.mark.parametrize("command", [
    "click 90 85", "right_click 90 85", "double_click 90 85", "drag 10 10 90 85",
    "scroll 90 85 0 60", 'type "草稿"', "press cmd+s",
])
def test_native_preflight_rejects_other_document_even_if_pixels_match(tmp_path, command):
    async def run():
        s = SkydiveAppSession(None, runtime(tmp_path, Script(), []))
        s.mode, s.display_id = "drive", 7
        s.client_capabilities = {"front_window", "front_app"}
        s.emit = s.request_cmd = AsyncMock()
        before = desktop_capture()
        s.latest_app_frame = desktop_capture(2, window="22:2:0,0,320,180")
        result = await s._wire_executor.execute(parse_action_line(command), before)
        assert not result.ok and result.error == "window_changed"
        s.request_cmd.assert_not_awaited()
    asyncio.run(run())


def test_native_live_preflight_small_control_and_drag_destination(tmp_path):
    from dataclasses import replace
    from skydive_agent.agent.screen_steps import input_guard

    async def run():
        s = SkydiveAppSession(None, runtime(tmp_path, Script(), []))
        s.mode, s.display_id = "drive", 7
        s.client_capabilities = {"front_window", "front_app"}
        s.emit = AsyncMock()
        s.request_cmd = AsyncMock(return_value={"ok": True})
        before = desktop_capture()
        s.latest_app_frame = desktop_capture(2, changed=(85, 83, 98, 91))
        for line in ("click 90 85", "drag 12 10 90 85", "drag 90 85 190 100"):
            result = await s._wire_executor.execute(parse_action_line(line), before)
            assert result.error == "target_changed"
        s.request_cmd.assert_not_awaited()
        assert input_guard(before, s.latest_app_frame, parse_action_line("click 280 470"), "normalized") == "target_changed"
        # An unrelated notification must not make a valid control disappear.
        cmd = parse_action_line('click 90 85 target="书签"')
        s.latest_app_frame = desktop_capture(3, changed=(250, 50, 285, 65))
        s._capture_fresh_frame = AsyncMock(side_effect=lambda seq, **options: desktop_capture(seq))
        assert (await s._wire_executor.execute(cmd, before)).ok
        s._capture_fresh_frame.assert_not_awaited()
        item = s.request_cmd.await_args.args[1]
        assert (item["expected_window"], item["expected_app"]) == (before.front_window, before.front_app)
        s.latest_app_frame = replace(before, ts=1.)
        assert (await s._wire_executor.execute(cmd, before)).ok
        s._capture_fresh_frame.assert_awaited_once()
        s._capture_fresh_frame = AsyncMock(return_value=None)
        assert (await s._wire_executor.execute(cmd, before)).error == "missing_focus_frame"
        assert s.request_cmd.await_count == 2
    asyncio.run(run())


def test_focus_metadata_survives_capture_dedup_and_scaling(tmp_path):
    from skydive_agent.agent.screen_steps import same_context
    rt = runtime(tmp_path, Script(), [])
    a = desktop_capture(app="com.apple.TextEdit")
    b = desktop_capture(2, app="com.apple.TextEdit", window="22:2:0,0,320,180")
    saved = rt._store_captured_frame(a, "before")
    later = rt._ingest_live_frame(b, label="after")
    assert later.seq > saved.seq and not same_context(saved, later)
    assert rt._downscale_frame(later, 160).front_window == b.front_window
    assert saved.front_window == a.front_window
    rt.push_live_stream_update(frame=a)
    rt.push_live_stream_update(frame=b)
    assert len(rt._live_stream_frames) == 2


def test_named_control_rejection_uses_measured_hint_and_replans(tmp_path):
    from skydive_agent.agent.screen_steps import location_hint

    class Check(Script):
        turns_seen = 0

        async def stream_fast_action(self, messages):
            self.turns_seen += 1
            if self.turns_seen == 2:
                assert "NOT executed" in str(messages[-1]) and "(160,45)" in str(messages[-1])
                assert "image_url" in str(messages[-1])
            async for line in super().stream_fast_action(messages):
                yield line

    calls = []
    llm = Check('click 40 45 target="共享"', 'click 160 45 target="共享"', 'done "已打开面板"')
    rt = runtime(tmp_path, llm, calls)
    rt.native_front_check = rt.cfg.agent.verify_each_action = True
    rt._fresh_frame_provider = lambda seq: desktop_capture(
        seq, app="com.apple.finder", changed=(149, 41, 181, 52) if seq > 2 else None)

    async def execute(cmd, frame):
        calls.append(cmd.raw)
        if len(calls) == 1:
            return ActionResult(command=cmd, ok=False, error="target_label_mismatch:hint=5000,2500")
        return ActionResult(command=cmd)
    rt.executor.inner = CallbackExecutor(execute)
    result = asyncio.run(rt.submit_text("打开共享面板"))
    assert result["status"] == "completed" and not llm.reflections
    assert calls == ['click 40 45 target="共享"', 'click 160 45 target="共享"', 'done "已打开面板"']
    assert not location_hint("target_label_mismatch:hint=99999,200", desktop_capture(), "pixel")
    assert rt._frame_seq == 3


def test_native_done_after_unchanged_action_needs_verification(tmp_path):
    llm = Script("click 120 100", 'done "已成功"')
    rt = runtime(tmp_path, llm, [])
    rt.native_front_check = rt.cfg.agent.verify_each_action = True
    rt._fresh_frame_provider = lambda seq: desktop_capture(seq, app="com.apple.Notes")
    result = asyncio.run(rt.submit_text("新建文件夹"))
    assert result["status"] == "paused" and llm.reflections == 1



@pytest.mark.parametrize("failed", [True, False])
def test_realtime_one_effect_per_sent_frame_and_no_optimistic_done(failed):
    from skydive_agent.llm.realtime_bridge import RealtimeSessionBridge

    async def run():
        initial = desktop_capture()
        second = desktop_capture(2, window="22:2:0,0,320,180")
        closed, pulled, finished = AsyncMock(), AsyncMock(side_effect=desktop_capture), asyncio.Event()
        operations = []

        async def execute(cmd, frame):
            operations.append((cmd.verb, frame))
            return ActionResult(cmd, ok=not failed, error="window_changed" if failed else None)

        bridge = RealtimeSessionBridge(
            cfg_getter=lambda: AppConfig().llm, coord_space_getter=lambda: "pixel",
            max_steps_getter=lambda: 6, latest_frame_getter=lambda: second, fresh_frame_capturer=pulled,
            action_executor=execute, event_emitter=AsyncMock(), label_setter=AsyncMock(),
            on_task_open=AsyncMock(), on_task_close=closed, pcm24_to_16k=lambda x: x,
        )
        bridge.provider = "openai_realtime"
        bridge._ws_send = AsyncMock()
        await bridge._attach_openai_screen_item_if_needed(initial)
        bridge._enqueue_text_delta("click 200 ")
        await bridge._attach_openai_screen_item_if_needed(second)
        bridge._enqueue_text_delta('300\ntype "wrong"\ndone "ok"\n')
        bridge._enqueue_turn_complete()
        original = bridge._on_turn_finished

        async def wrap():
            await original()
            finished.set()

        bridge._on_turn_finished = wrap
        worker = asyncio.create_task(bridge._action_worker_loop())
        try:
            await asyncio.wait_for(finished.wait(), 2)
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
        assert operations == [("click", initial)]
        if failed:
            closed.assert_awaited_once_with("paused", "window_changed")
        else:
            closed.assert_not_awaited()
            pulled.assert_awaited_once()
    asyncio.run(run())


def test_media_focus_metadata_round_trip(tmp_path):
    from skydive_agent.api.skydive_session import MEDIA_HEADER

    async def run():
        s = SkydiveAppSession(None, runtime(tmp_path, Script(), []))
        s._maybe_trigger_screen_watch = AsyncMock()
        image = desktop_capture()
        for seq, kind in enumerate(["media.frame.meta", "media.frame.result"], 1):
            await s.handle_binary(MEDIA_HEADER.pack(1, 0.1, seq) + image.jpeg_bytes)
            fut = s._fresh_frame_futures["a"] = asyncio.get_running_loop().create_future()
            await s.handle_json(json.dumps({"type": kind, "data": {
                "display": 7, "seq": seq, "request_id": "a", "ok": True,
                "front_window": image.front_window, "front_app": image.front_app,
                "regions": [{"label": "Save", "role": "AXButton", "source": "ax",
                             "x": 5000, "y": 2500, "enabled": True}],
            }}))
            if kind.endswith("result"):
                assert fut.result().front_window == image.front_window
                assert fut.result().regions[0].label == "Save"
            copy = s._provide_latest_frame(seq)
            assert (copy.front_app, copy.front_window) == (image.front_app, image.front_window)
    asyncio.run(run())


@pytest.mark.parametrize("same_document", [True, False])
def test_replan_moved_window_but_never_carry_input_into_another_document(tmp_path, same_document):
    calls = []
    llm = Script("click 40 45", "click 90 45", 'done "已展开"')
    rt = runtime(tmp_path, llm, calls)
    rt.native_front_check = rt.cfg.agent.verify_each_action = True
    window = "22:1:50,0,320,180" if same_document else "22:2:50,0,320,180"
    rt._fresh_frame_provider = lambda seq: desktop_capture(seq) if seq == 1 else desktop_capture(
        seq, window=window, changed=(85, 35, 100, 50) if seq > 2 else None)

    async def execute(cmd, frame):
        calls.append(cmd.raw)
        if len(calls) == 1:
            return ActionResult(cmd, ok=False, error="window_changed")
        return ActionResult(cmd)
    rt.executor.inner = CallbackExecutor(execute)
    result = asyncio.run(rt.submit_text("展开菜单"))
    if same_document:
        assert result["status"] == "completed"
        assert calls == ["click 40 45", "click 90 45", 'done "已展开"']
    else:
        assert result["status"] == "paused"
        assert calls[1].startswith("say ") and len(calls) == 2


def test_open_panel_below_tab_does_not_make_same_tab_a_new_target():
    from skydive_agent.agent.screen_steps import compare, unchanged_hit

    before = desktop_capture()
    expanded = desktop_capture(2, changed=(5, 54, 286, 123))
    cmd = parse_action_line("click 124 45")
    assert compare(before, expanded, cmd, "pixel").changed
    assert unchanged_hit(before, expanded, cmd, "pixel")
    replaced = desktop_capture(3, changed=(120, 42, 129, 49))
    assert not unchanged_hit(before, replaced, cmd, "pixel")


def test_unique_native_activation_uses_current_control_across_apps():
    from dataclasses import replace
    from skydive_agent.agent.desktop_observation import parse_regions, resolve_activation

    source = {"label": "共享", "role": "AXButton", "source": "ax", "x": 5000, "y": 2500, "enabled": True}
    cmd = parse_action_line('@M3 activate "共享" expect_ui="拷贝链接"')
    for bundle in ("com.apple.finder", "com.apple.Safari", "com.microsoft.Excel"):
        frame = replace(desktop_capture(app=bundle), regions=parse_regions([source]))
        assert resolve_activation(cmd, frame, "pixel").args == {
            "x": 160, "y": 45, "target_label": "共享", "expect_ui": "拷贝链接", "cursor_id": 2,
        }
        moved = replace(frame, regions=parse_regions([dict(source, x=7000)]))
        assert resolve_activation(cmd, moved, "pixel").args["x"] == 224
        for observations in ([source, dict(source, x=7000)], [dict(source, enabled=False)],
                             [dict(source, source="ocr")]):
            assert resolve_activation(cmd, replace(frame, regions=parse_regions(observations)), "pixel") is None


@pytest.mark.parametrize("show_result", [True, False])
def test_native_action_completion_requires_observed_postcondition(tmp_path, show_result):
    from dataclasses import replace
    from skydive_agent.agent.desktop_observation import parse_regions

    target = {"label": "共享", "role": "AXButton", "source": "ax", "x": 5000, "y": 2500, "enabled": True}
    effect = {"label": "拷贝链接", "role": "text", "source": "ocr", "x": 5000, "y": 5000}
    calls = []

    class Verifier(Script):
        def __init__(self):
            self.turns_seen = 0
            super().__init__('activate "共享" expect_ui="拷贝链接"', 'done "任务完成"',
                             'done "任务完成"', 'done "任务完成"')

        async def stream_fast_action(self, messages):
            self.turns_seen += 1
            if self.turns_seen == 1:
                assert "AXButton (160,45)" in str(messages[-1])
            async for line in super().stream_fast_action(messages):
                yield line

        async def reflect_low_thinking(self, messages):
            self.reflections += 1
            return LLMCallResult(content=json.dumps(dict(
                task_completed=True, should_continue=False, next_action_plan="",
            )), elapsed_ms=1)

    llm = Verifier()
    rt = runtime(tmp_path, llm, calls)
    rt.native_front_check = rt.cfg.agent.verify_each_action = rt.native_observation = True

    async def pull(seq, *, inspect_text=False):
        regions = parse_regions([target, effect] if show_result and seq > 1 else [target])
        if seq == 2:
            assert inspect_text
        box = (150, 83, 176, 96) if show_result and seq > 1 else None
        return replace(desktop_capture(seq, changed=box), regions=regions)

    rt._fresh_frame_provider = pull
    result = asyncio.run(rt.submit_text("点击共享，打开共享面板"))
    assert result["status"] == ("completed" if show_result else "paused")
    assert calls[0] == 'activate "共享" expect_ui="拷贝链接"'
    if show_result:
        assert llm.reflections == 0
        assert "Previously verified" in rt.history.verified_control_hints(
            replace(desktop_capture(), regions=parse_regions([target])), "打开共享")
    else:
        assert not any(line.startswith("done") for line in calls)
        assert llm.reflections == 1


def observed_frame(seq=1, *, checked=False, label="自动换行", x=5000, changed=None):
    from dataclasses import replace
    from skydive_agent.agent.desktop_observation import parse_regions

    region = dict(label=label, source="ax", role="AXCheckBox", x=x, y=2500,
                  w=800, h=900, enabled=True, checked=checked)
    return replace(desktop_capture(seq, changed=changed), regions=parse_regions([region]))


def make_native(tmp_path, llm, calls, pull):
    rt = runtime(tmp_path, llm, calls)
    rt.native_front_check = rt.cfg.agent.verify_each_action = rt.native_observation = True
    rt._fresh_frame_provider = pull
    return rt


def test_bounds_promote_only_enabled_unambiguous_control():
    from dataclasses import replace
    from skydive_agent.agent.desktop_plan import bind_hit
    frame = observed_frame()
    r, = frame.regions
    cmd = parse_action_line("click 150 45")
    assert bind_hit(cmd, frame, "pixel").args == dict(x=160, y=45, target_label=r.label)
    assert bind_hit(cmd, replace(frame, regions=(r, r)), "pixel") is None
    assert bind_hit(cmd, replace(frame, regions=(replace(r, enabled=False),)), "pixel") is None
    for item in (replace(r, source="ocr"), replace(r, x=6000), replace(r, width=0)):
        assert bind_hit(cmd, replace(frame, regions=(item,)), "pixel") is cmd


def test_no_llm_verified_multi_step_relocates_and_does_not_toggle_twice(tmp_path):
    calls = []
    def pull(seq, **_):
        from dataclasses import replace
        a = observed_frame(seq, checked=seq >= 2)
        b = observed_frame(seq, label="状态栏", checked=seq >= 3, x=3000 if seq == 1 else 8000)
        return replace(a, regions=a.regions+b.regions)

    rt = make_native(tmp_path, Script(), calls, pull)
    result = asyncio.run(rt.submit_text("勾选自动换行，然后勾选状态栏"))
    assert result["status"] == "completed", result
    assert calls == ['activate "自动换行"', 'activate "状态栏"']
    assert result["steps"][1]["actions"][0]["args"]["x"] == 256
    calls.clear()
    result = asyncio.run(rt.submit_text("勾选状态栏"))
    assert result["status"] == "completed" and not calls


def test_switch_requires_state_even_when_pixels_change(tmp_path):
    class Optimist(Script):
        async def reflect_low_thinking(self, messages):
            return LLMCallResult(content=json.dumps(dict(task_completed=True, should_continue=False,
                                                         next_action_plan="")), elapsed_ms=1)
    calls = []
    rt = make_native(tmp_path, Optimist('say "完成"\ndone'), calls,
                     lambda seq, **k: observed_frame(seq, changed=(130, 25, 174, 59) if seq > 1 else None))
    result = asyncio.run(rt.submit_text("勾选自动换行"))
    assert result["status"] == "paused", result
    assert calls[0] == 'activate "自动换行"' and 'say "完成"' not in calls


def test_recovery_needs_new_evidence_and_has_absolute_limit():
    from skydive_agent.agent.desktop_plan import Recovery
    a = Recovery()
    assert a.allow(observed_frame(), "target_changed") and a.allow(observed_frame(), "stalled")
    assert not a.allow(observed_frame(changed=(0, 0, 30, 15)), "stalled")
    assert a.allow(observed_frame(checked=True), "stalled")
    assert a.allow(observed_frame(label="next"), "stalled")
    assert not a.allow(observed_frame(label="another"), "stalled")


def test_icon_hint_only_unique_unambiguous_nearby_match():
    from skydive_agent.agent.desktop_plan import icon_hint

    cmd = parse_action_line("click 100 70")
    before = desktop_capture(changed=(94, 64, 106, 76))
    after = desktop_capture(changed=(116, 64, 128, 76))
    assert "(122,70)" in icon_hint(before, after, cmd, "pixel")
    assert not icon_hint(before, after, parse_action_line("click 200 70"), "pixel")
    assert not icon_hint(before, before, cmd, "pixel")


def test_unknown_delivery_recaptures_once_and_never_retypes(tmp_path):
    calls = []
    rt = make_native(tmp_path, Script('type "草稿"'), calls, lambda seq, **k: observed_frame(seq))
    async def execute(cmd, frame):
        calls.append(cmd.verb)
        return ActionResult(cmd, ok=False, error="input_unconfirmed")
    rt.executor = CallbackExecutor(execute)
    result = asyncio.run(rt.submit_text("输入“草稿”"))
    assert result["status"] == "paused" and calls == ["type", "say"]
    assert rt._frame_seq == 2


def test_local_field_confirmation_without_returning_value(tmp_path):
    calls = []
    rt = make_native(tmp_path, Script('type "草稿"'), calls, lambda seq, **k: observed_frame(seq))
    async def execute(cmd, frame):
        calls.append(cmd.verb)
        return ActionResult(cmd, input_verified=True)
    rt.executor = CallbackExecutor(execute)
    result = asyncio.run(rt.submit_text("输入“草稿”"))
    assert result["status"] == "completed" and calls == ["type"]


def test_stream_is_still_generating_when_verification_starts(tmp_path):
    async def run():
        ready = asyncio.Event()
        class SlowTail(Script):
            async def stream_fast_action(self, messages):
                yield "click 150 45\n"
                await asyncio.wait_for(ready.wait(), .8)
                yield 'done "乐观预测"\n'
        def pull(seq, **k):
            if seq > 1:
                ready.set()
            return observed_frame(seq, changed=(156, 38, 179, 49) if seq > 1 else None)
        calls = []
        rt = make_native(tmp_path, SlowTail(), calls, pull)
        rt.cfg.agent.max_steps_per_task = 1
        result = await rt.submit_text("设置当前页面的显示方式")
        assert ready.is_set() and "error" not in result, result
        assert calls == ["click 150 45"]
    asyncio.run(run())


def test_strategy_aggregates_are_scoped_and_fallback_is_safe(tmp_path):
    from skydive_agent.context.strategy_store import StrategyStore
    store = StrategyStore(tmp_path)
    for _ in range(3):
        store.update("com.apple.Safari", "point", False, 40)
    assert store.update("com.apple.Safari") == "inspect"
    assert not store.update("com.apple.finder")
    assert not StrategyStore(tmp_path / "missing").update("com.apple.finder", "point", True, 5)


def test_voice_pause_status_append_and_continue_preserve_identity(tmp_path):
    async def run():
        s = SkydiveAppSession(None, runtime(tmp_path, Script(), []))
        s.emit = AsyncMock()
        rt = s.runtime
        rt._state = "running"
        rt._current_goal = "整理工作簿"
        rt._steerable = True
        s._active_task_id = "test"
        s._tasks["test"] = dict(task_id="test", state="active", title="整理工作簿", step=2)
        for sentence in ("暂停", "到哪一步了？", "好的", "完成后再打开日历"):
            await s._start_task(sentence, source="voice")
            rt.set_soft_pause(False)
            assert rt.user_paused and not rt._resume_event.is_set()
            assert s._active_task_id == "test" and rt._current_goal == "整理工作簿"
        assert s._following == [("打开日历", "voice")]
        await s._start_task("继续", source="voice")
        assert rt._resume_event.is_set()
        await s._start_task("改成按月份分组", source="voice")
        assert rt._revision == 1 and "按月份分组" in rt._current_goal
        await s._start_task("停止", source="voice")
        assert not s._following and rt.is_idle
    asyncio.run(run())


def test_revision_during_model_discards_old_click(tmp_path):
    async def run():
        calls = []
        class Revise(Script):
            n = 0
            async def stream_fast_action(self, messages):
                self.n += 1
                if self.n == 1:
                    assert rt.steer("改成查看图表")
                    yield "click 30 40\n"
                elif self.n == 2:
                    assert "改成查看图表" in str(messages[-1])
                    yield "click 150 45\n"
                else:
                    yield 'done "已查看"\n'
        rt = make_native(tmp_path, Revise(), calls,
                         lambda seq, **k: observed_frame(seq, changed=(156, 38, 179, 49) if seq > 2 else None))
        result = await rt.submit_text("查看报表")
        assert result["status"] == "completed", result
        assert "click 30 40" not in calls and calls[0] == "click 150 45"
    asyncio.run(run())


def test_native_file_metadata_no_overwrite_and_no_shell(tmp_path):
    from skydive_agent.agent.native_tasks import NativeTask
    (tmp_path/"Desktop").mkdir()
    task = NativeTask.parse("在桌面新建名为“月报”的文件夹")
    assert task.perform(tmp_path)[0]
    assert not task.perform(tmp_path)[0]
    assert "1 个" in NativeTask.parse("桌面上有多少个文件夹").perform(tmp_path)[1]
    for text in ("在桌面新建名为“../月报”的文件夹", "在桌面新建名为“.”的文件夹",
                 "输入“打开日历”", "不要检查Safari是否在运行", "查看下载后删除文件"):
        assert NativeTask.parse(text) is None


def test_native_queries_parallel_on_four_cursors(tmp_path, monkeypatch):
    import threading
    from skydive_agent.agent.native_tasks import NativeTask
    async def run():
        s = SkydiveAppSession(None, runtime(tmp_path, Script(), []))
        s.emit = AsyncMock()
        s.runtime.native_drive = s.runtime.native_front_check = True
        s.runtime.cfg.agent.device_target = "macos"
        barrier = threading.Barrier(4)
        def query(task):
            barrier.wait(timeout=2)
            return True, "本机结果"
        monkeypatch.setattr(NativeTask, "perform", query)
        await s._start_task("分别检查Safari、日历、计算器和Excel是否在运行", source="voice")
        assert len(s.cursor_tasks.jobs) == 4
        await asyncio.gather(*(job.worker for job in s.cursor_tasks.jobs.values()))
        assert all(rec["state"] == "done" for rec in s._tasks.values()), s._tasks
        assert s.cursor_tasks.generation == 0
    asyncio.run(run())


def test_unverified_action_goal_rejects_optimistic_reply(tmp_path):
    class Optimist(Script):
        async def reflect_low_thinking(self, messages):
            return LLMCallResult(content=json.dumps(dict(task_completed=True, should_continue=False,
                                                         next_action_plan="")), elapsed_ms=1)
    calls = []
    rt = make_native(tmp_path, Optimist('say "已完成"\ndone "已完成"'), calls,
                     lambda seq, **k: observed_frame(seq))
    result = asyncio.run(rt.submit_text("新建一个空白工作簿"))
    assert result["status"] == "paused" and all("已完成" not in line for line in calls)


def test_ocr_does_not_trigger_action_on_its_own(tmp_path):
    from dataclasses import replace
    from skydive_agent.agent.desktop_plan import Checklist
    plan = Checklist.build("点击预览")
    frame = observed_frame(label="预览")
    r = replace(frame.regions[0], role="text", source="ocr", checked=None)
    frame = replace(frame, regions=(r,))
    assert not plan.propose(frame, "pixel")
    assert plan.allowed(parse_action_line("click 160 45"), frame)
    assert not plan.allowed(parse_action_line("click 120 45"), frame)
    assert not plan.allowed(parse_action_line("click 160 45"), replace(frame, regions=(r, r)))


def test_checked_while_waiting_never_gets_a_second_click(tmp_path):
    calls = []
    rt = make_native(tmp_path, Script(), calls, lambda seq, **k: observed_frame(seq, checked=seq > 1))
    async def execute(cmd, frame):
        calls.append(cmd.verb)
        return ActionResult(cmd, ok=False, error="target_changed")
    rt.executor = CallbackExecutor(execute)
    result = asyncio.run(rt.submit_text("勾选自动换行"))
    assert result["status"] == "completed" and calls == ["click"], result


def test_wire_rechecks_pause_after_preflight(tmp_path):
    async def run():
        s = SkydiveAppSession(None, runtime(tmp_path, Script(), []))
        s.emit, s.request_cmd = AsyncMock(), AsyncMock()
        s.client_capabilities = {"front_window"}
        s.runtime.cfg.agent.device_target = "macos"
        s.mode = "drive"
        s.runtime._active_task = asyncio.current_task()
        frame = s.latest_app_frame = observed_frame()
        async def hold_during_check(cmd, frame):
            s.runtime.hold(True)
        s._wire_executor._preflight = hold_during_check
        result = await s._wire_executor.execute(parse_action_line("click 160 45"), frame)
        assert not result.ok and result.error == "target_changed"
        s.request_cmd.assert_not_awaited()
        s.runtime._active_task = None
    asyncio.run(run())


def test_sequential_app_checks_need_each_foreground_identity(tmp_path):
    calls = []
    bundles = ["com.apple.Notes", "com.apple.finder", "com.apple.Safari"]
    rt = make_native(tmp_path, Script(), calls,
                     lambda seq, **kw: desktop_capture(seq, app=bundles[seq-1]))
    result = asyncio.run(rt.submit_text("打开Finder，然后打开Safari"))
    assert result["status"] == "completed", result
    assert calls == ['open_app "Finder"', 'open_app "Safari"']


def test_queued_task_runs_only_after_success(tmp_path):
    async def run():
        s = SkydiveAppSession(None, runtime(tmp_path, Script(), []))
        s.emit = AsyncMock()
        s._start_task = AsyncMock()
        s._following.append(("打开日历", "voice"))
        await s.runtime._emit("task.completed", status="paused", total_steps=1)
        assert not s._following
        s._start_task.assert_not_called()
        s._following.append(("打开日历", "voice"))
        await s.runtime._emit("task.completed", status="completed", total_steps=2)
        await s._follow_worker
        s._start_task.assert_awaited_once_with("打开日历", source="voice")
    asyncio.run(run())


def test_instruction_only_uses_verbatim_spans():
    from skydive_agent.agent.instruction import field_edit, validate
    goal = "帮我把客户简称改为星河"
    plan = dict(steps=[goal], target="客户简称", value="星河", check="field")
    hint = validate(json.dumps(plan), goal)
    assert field_edit(goal, "text", hint).names == ("客户简称",)
    assert not field_edit(goal, "text")
    assert not validate(json.dumps(plan), "不要" + goal)
    for change in [dict(steps=[goal, "提交"]), dict(value="星河集团"), dict(target="模板名称"), dict(check=[])]:
        assert not validate(json.dumps({**plan, **change}), goal)
    for utterance in ("不要把控件名称改为测试", "把标题改为测试并点击保存", "把文件名称改成草稿", "把备注改为A，然后提交"):
        assert not field_edit(utterance, "voice")
    assert field_edit("把空间名称改为示例审批", "text").names == ("空间名称",)
    assert field_edit("是改这个控件的名称，改成示例审批", "voice").names == ("控件名称",)
    assert field_edit("把备注改为“不要提交，先审核”", "text").value == "不要提交，先审核"


@pytest.mark.parametrize("scenario", ["verified", "ambiguous", "timeout", "unconfirmed", "changed", "invented"])
def test_named_field_one_instruction_pass_and_no_blind_replay(tmp_path, scenario):
    from dataclasses import replace
    from skydive_agent.agent.desktop_observation import parse_regions
    goal = "把空间名称改为示例审批"
    llm = Script()
    plan = dict(steps=[goal], target="空间名称", value="示例审批", check="field")
    if scenario == "invented":
        plan["value"] = "示例审批并保存"
    llm.organize_instruction = AsyncMock(return_value=(json.dumps(plan), {}))
    if scenario == "timeout":
        llm.organize_instruction.side_effect = asyncio.TimeoutError()
    sent, inspected = [], []

    async def pull(seq, **opts):
        if opts.get("inspect_fields"):
            inspected.append(opts["inspect_fields"])
        hit = dict(label="控件名称", role="AXTextField", source="ax", x=4000, y=5400,
                   enabled=True, field_token=f"bound-{len(inspected)}")
        return replace(desktop_capture(seq), regions=parse_regions([hit] * (2 if scenario == "ambiguous" else 1)))

    async def execute(cmd, frame):
        if cmd.verb != "type":
            assert cmd.verb == "say"
            return ActionResult(command=cmd)
        sent.append(cmd.args)
        if scenario == "changed" and len(sent) == 1:
            return ActionResult(command=cmd, ok=False, error="target_changed")
        return ActionResult(command=cmd, input_verified=scenario != "unconfirmed")

    rt = make_native(tmp_path, llm, [], pull)
    rt.native_drive = rt.native_fields = True
    rt.executor = CallbackExecutor(execute)
    result = asyncio.run(rt.submit_text(goal, source="voice"))
    llm.organize_instruction.assert_awaited_once()
    assert llm.organize_instruction.await_args.args[0][-1] == {"role": "user", "content": goal}
    assert inspected == [["空间名称", "控件名称"]] * (2 if scenario in ("ambiguous", "changed") else 1)
    assert result["status"] == ("paused" if scenario in ("ambiguous", "unconfirmed") else "completed")
    assert len(sent) == (0 if scenario == "ambiguous" else 2 if scenario == "changed" else 1)
    for index, args in enumerate(sent, 1):
        assert args == dict(text="示例审批", field_token=f"bound-{index}")


def test_bound_field_wire_verification_and_consent(tmp_path):
    from skydive_agent.types import ActionCommand

    async def run():
        s = SkydiveAppSession(None, runtime(tmp_path, Script(), []))
        s.runtime.cfg.agent.device_target = "macos"
        s.mode, s.display_id = "drive", 7
        s.client_capabilities = {"front_window", "front_app", "field_replace"}
        s.emit = AsyncMock()
        s.request_cmd = AsyncMock(return_value={"ok": True, "input_verified": True})
        cmd = ActionCommand("type", dict(text="示例审批", field_token="unique"), 'type "示例审批"')
        s.latest_app_frame = desktop_capture()
        s.drive_consent = False
        assert not (await s._wire_executor.execute(cmd, s.latest_app_frame)).ok
        s.drive_consent = True
        assert (await s._wire_executor.execute(cmd, s.latest_app_frame)).input_verified
        s.request_cmd.assert_awaited_once()
        item = s.request_cmd.await_args.args[1]
        assert item["field_token"] == "unique" and item["expected_window"] == s.latest_app_frame.front_window
        assert item["line"] == 'type "示例审批"'
    asyncio.run(run())


def test_stop_bypasses_instruction_pass(tmp_path):
    llm = Script()
    llm.organize_instruction = AsyncMock()
    rt = make_native(tmp_path, llm, [], None)
    rt.native_drive = True
    assert asyncio.run(rt.submit_text("停止当前任务"))["status"] == "stopped"
    llm.organize_instruction.assert_not_awaited()


def test_relocating_field_cannot_switch_windows(tmp_path):
    from dataclasses import replace
    from skydive_agent.agent.desktop_observation import parse_regions
    calls = []

    async def pull(seq, **opts):
        if seq == 1:
            return desktop_capture(seq)
        hit = dict(label="备注", role="AXTextField", source="ax", x=4500, y=5400,
                   enabled=True, field_token="wrong-window")
        return replace(desktop_capture(seq, window="22:2:0,0,320,180"), regions=parse_regions([hit]))

    rt = make_native(tmp_path, Script(), calls, pull)
    rt.native_fields = rt.native_drive = True
    assert asyncio.run(rt.submit_text("把备注改为草稿"))["status"] == "paused"
    assert calls == ["say"]


def test_generic_instruction_guidance_precedes_execution(tmp_path):
    goal = "输入“草稿”"
    events = []

    class Prepared(Script):
        async def organize_instruction(self, messages):
            events.append("organize")
            return json.dumps(dict(steps=[goal], target="", value="草稿", check="field")), {}

        async def stream_fast_action(self, messages):
            events.append("plan")
            assert "回读原输入框的完整内容" in json.dumps(messages, ensure_ascii=False)
            yield 'type "草稿"\n'

    async def execute(cmd, frame):
        events.append(cmd.verb)
        return ActionResult(cmd, input_verified=True)

    rt = make_native(tmp_path, Prepared(), [], lambda seq, **kw: observed_frame(seq))
    rt.native_fields = rt.native_drive = True
    rt.executor = CallbackExecutor(execute)
    assert asyncio.run(rt.submit_text(goal))["status"] == "completed"
    assert events == ["organize", "plan", "type"]
