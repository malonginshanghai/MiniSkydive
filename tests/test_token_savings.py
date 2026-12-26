"""Token-saving gates: speculative partial gating, watch baseline skip, cloud prefill skip, usage telemetry."""
from __future__ import annotations

import asyncio
import io
import json
import time
from unittest.mock import AsyncMock

from PIL import Image

from skydive_agent.actions.executor import CallbackExecutor
from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.api.skydive_session import (
    SkydiveAppSession,
    _is_actionable_partial_for_speculation,
    _should_speculate_partial,
)
from skydive_agent.audio.asr import MockASR
from skydive_agent.config import AgentConfig, AppConfig, ContextConfig, LLMConfig, VADConfig
from skydive_agent.context.history_store import HistoryStore
from skydive_agent.context.memory import SharedKVCacheMemory32K
from skydive_agent.llm.client import LLMCallResult, UnifiedDualModeLLM
from skydive_agent.types import ActionResult, ScreenFrame


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 40), (200, 200, 200)).save(buf, format="JPEG", quality=70)
    return buf.getvalue()


# ---- 1) Speculative partial-speech gate (biggest token drain in real logs) ----

def test_partial_cue_detection_filters_chatter_and_keeps_commands():
    for cmd in (
        "在A列填入姓名",
        "然后帮我把第三列填上",
        "计算一下平均值",
        "open the spreadsheet",
        "点击保存按钮",
    ):
        assert _is_actionable_partial_for_speculation(cmd), cmd
    for chatter in ("你完成了吗？", "所以这个要", "说完了吗嗯？", "嗯，好的", "今天天气不错", ""):
        assert not _is_actionable_partial_for_speculation(chatter), chatter


def test_should_speculate_partial_gate_rules():
    cfg = AgentConfig(early_action_on_partial=True, early_action_min_chars=8, early_action_max_per_utterance=3)
    # Actionable + long enough -> allowed.
    assert _should_speculate_partial(cfg, "在A列填入姓名", cleaned_len=7, attempt_count=0, last_partial_len=0, acted_count=0) is False
    assert _should_speculate_partial(cfg, "在A列填入姓名测试", cleaned_len=8, attempt_count=0, last_partial_len=0, acted_count=0) is True
    # Chatter never spends a speculative call even when long.
    assert _should_speculate_partial(cfg, "你刚才说的那个事情完成了吗", cleaned_len=14, attempt_count=0, last_partial_len=0, acted_count=0) is False
    # Per-utterance attempt cap and growth requirement.
    assert _should_speculate_partial(cfg, "打开计算器", cleaned_len=5, attempt_count=0, last_partial_len=0, acted_count=3) is False
    assert _should_speculate_partial(cfg, "然后点击保存", cleaned_len=7, attempt_count=1, last_partial_len=6, acted_count=0) is False
    assert _should_speculate_partial(cfg, "然后点击保存按钮", cleaned_len=9, attempt_count=1, last_partial_len=4, acted_count=0) is True
    # Disabled feature stays disabled.
    assert _should_speculate_partial(AgentConfig(early_action_on_partial=False), "打开计算器并输入文字", cleaned_len=10, attempt_count=0, last_partial_len=0, acted_count=0) is False


# ---- 2) Screen-watch baseline frames must not buy an LLM call ----

def test_screen_watch_skips_stream_baseline_and_reconnect_frames(tmp_path):
    async def check():
        cfg = AppConfig(vad=VADConfig(backend="energy"), agent=AgentConfig(dry_run=True, proactive_screen_watch=True))
        cfg.context.runs_dir = str(tmp_path)
        rt = SkyDiveRuntime(cfg, llm=object(), asr=MockASR(), history=HistoryStore(tmp_path, session_id="watch-baseline"))
        session = SkydiveAppSession(None, rt)
        session.live_on = True
        session.runtime.submit_screen_watch = AsyncMock()
        frame = ScreenFrame(jpeg_bytes=_jpeg(), width=64, height=40, seq=1, ts=time.time())

        # First frame of a capture stream (seq=1, ~100% "change") is a baseline, not a real change.
        await session._maybe_trigger_screen_watch({"seq": 1, "change_ratio": 1.0}, frame_override=frame)
        assert session.runtime.submit_screen_watch.await_count == 0

        # A genuine later change still triggers the proactive watch.
        await session._maybe_trigger_screen_watch({"seq": 5, "change_ratio": 0.2}, frame_override=frame)
        assert session.runtime.submit_screen_watch.await_count == 1

        # Reconnect resets the stream seq backwards (e.g. 60 -> 1): skip its baseline again.
        session._watch_last_seq = 60
        await session._maybe_trigger_screen_watch({"seq": 1, "change_ratio": 1.0}, frame_override=frame)
        assert session.runtime.submit_screen_watch.await_count == 1
        await session._maybe_trigger_screen_watch({"seq": 2, "change_ratio": 0.3}, frame_override=frame)
        assert session.runtime.submit_screen_watch.await_count == 1  # throttled interval not elapsed yet

    asyncio.run(check())


def test_idle_watch_goes_silent_after_four_noops(tmp_path):
    async def check():
        cfg = AppConfig(vad=VADConfig(backend="energy"), agent=AgentConfig(dry_run=True, proactive_screen_watch=True))
        cfg.context.runs_dir = str(tmp_path)
        rt = SkyDiveRuntime(cfg, llm=object(), asr=MockASR(), history=HistoryStore(tmp_path, session_id="watch-silent"))
        session = SkydiveAppSession(None, rt)
        session.live_on = True
        session.runtime.submit_screen_watch = AsyncMock()
        session._consecutive_watch_noops = 4
        session._last_bg_archive_at = float("-inf")
        frame = ScreenFrame(jpeg_bytes=_jpeg(), width=64, height=40, seq=10, ts=time.time())
        await session._maybe_trigger_screen_watch({"change_ratio": 0.5}, frame_override=frame)
        assert session.runtime.submit_screen_watch.await_count == 0  # silent archive mode, zero LLM

    asyncio.run(check())


# ---- 3) Cloud endpoints auto-cache prefixes: skip wasted local-KV prefill requests ----

def test_remote_prefix_cache_detection():
    cloud = UnifiedDualModeLLM(LLMConfig(base_url="https://api.deepseek.com", model="deepseek-flash"))
    local = UnifiedDualModeLLM(LLMConfig(base_url="http://127.0.0.1:8000/v1", model="deepseek-v4"))
    assert cloud.uses_remote_prefix_cache() is True
    assert local.uses_remote_prefix_cache() is False
    asyncio.run(cloud.aclose())
    asyncio.run(local.aclose())


def test_background_prefill_skipped_for_cloud_prefix_cache(tmp_path):
    class CloudLLM:
        last_usage: dict = {}
        last_ttft_ms = None
        prefill_called = False

        def uses_remote_prefix_cache(self) -> bool:
            return True

        async def prefill_cache(self, messages):  # pragma: no cover - must not run
            self.prefill_called = True
            return 1.0

    async def check():
        cfg = AppConfig(vad=VADConfig(backend="energy"), agent=AgentConfig(dry_run=True))
        cfg.context.runs_dir = str(tmp_path)
        llm = CloudLLM()
        rt = SkyDiveRuntime(cfg, llm=llm, asr=MockASR(), history=HistoryStore(tmp_path, session_id="prefill-skip"))
        rt.memory._needs_prefill = True
        rt._schedule_background_prefill()
        await asyncio.sleep(0)
        assert llm.prefill_called is False
        assert rt.memory.needs_prefill is False

    asyncio.run(check())


# ---- 4) Provider-billed usage accounting + [USAGE] telemetry ----

def test_memory_usage_totals_support_deepseek_and_openai_usage_shapes():
    mem = SharedKVCacheMemory32K("sys", ContextConfig())
    assert mem.usage_totals() == {"calls": 0, "prompt": 0, "cached": 0, "uncached": 0, "completion": 0}
    mem.record_usage({"prompt_tokens": 1000, "completion_tokens": 40, "prompt_cache_hit_tokens": 800, "prompt_cache_miss_tokens": 200})
    mem.record_usage({"prompt_tokens": 500, "completion_tokens": 10, "prompt_tokens_details": {"cached_tokens": 300}})
    mem.record_usage({"prompt_tokens": 200, "completion_tokens": 5})
    totals = mem.usage_totals()
    assert totals == {"calls": 3, "prompt": 1700, "cached": 1100, "uncached": 600, "completion": 55}


def test_usage_line_is_logged_per_task(tmp_path, capsys):
    class UsageLLM:
        last_usage = {"prompt_tokens": 2000, "prompt_cache_hit_tokens": 1600, "completion_tokens": 25}
        last_ttft_ms = 3.0

        async def stream_fast_action(self, messages):
            yield 'done "ok"\n'

        async def reflect_low_thinking(self, messages) -> LLMCallResult:
            return LLMCallResult(content=json.dumps({"task_completed": True, "should_continue": False, "next_action_plan": ""}), elapsed_ms=1.0)

        async def aclose(self) -> None:
            return None

    async def exec_cb(cmd, frame):
        return ActionResult(command=cmd, ok=True, simulated=True)

    async def check():
        cfg = AppConfig(vad=VADConfig(backend="energy"), agent=AgentConfig(dry_run=True, reflect_mode="fast", workflow_cache_enabled=False))
        cfg.context.runs_dir = str(tmp_path)
        rt = SkyDiveRuntime(
            cfg,
            llm=UsageLLM(),
            asr=MockASR(),
            executor=CallbackExecutor(exec_cb),
            history=HistoryStore(tmp_path, session_id="usage-log"),
            frame_provider=lambda seq: ScreenFrame(jpeg_bytes=_jpeg(), width=320, height=180, seq=seq, ts=time.time()),
        )
        await rt.submit_text("你好呀", wait=True)

    asyncio.run(check())
    out = capsys.readouterr().out
    assert "[USAGE] task=action" in out
    assert "llm_calls=1" in out
    assert "prompt=2000" in out
    assert "cached=1600(80%)" in out
    assert "uncached=400" in out
    assert "out=25" in out


def test_metered_watch_only_after_explicit_monitoring(tmp_path):
    class WatchModel:
        last_usage = {}
        last_ttft_ms = 0

        async def stream_fast_action(self, messages):
            yield 'say "我会留意"\ndone "watching"\n'

    async def run():
        cfg = AppConfig(vad=VADConfig(backend="energy"))
        cfg.context.runs_dir = str(tmp_path)
        cfg.agent.proactive_screen_watch = True
        cfg.agent.watch_requires_request = True
        cfg.agent.workflow_cache_enabled = False
        s = SkydiveAppSession(None, SkyDiveRuntime(cfg, llm=WatchModel(), asr=MockASR()))
        s.live_on = True
        s.emit = AsyncMock()
        s.runtime.submit_screen_watch = AsyncMock()
        s.latest_app_frame = ScreenFrame(_jpeg(), 64, 40, seq=5)
        await s._maybe_trigger_screen_watch({"seq": 5, "change_ratio": .4})
        s.runtime.submit_screen_watch.assert_not_awaited()
        s.runtime.executor = CallbackExecutor(AsyncMock(side_effect=lambda cmd, frame: ActionResult(cmd)))
        await s.runtime.submit_text("请在下载完成时提醒我")
        assert s.runtime._active_watch_items == ["请在下载完成时提醒我"]
        s.runtime.last_action_finished_at = 0
        await s._maybe_trigger_screen_watch({"seq": 6, "change_ratio": .4})
        s.runtime.submit_screen_watch.assert_awaited_once()
        await s.runtime.stop_current(reason="user_esc")
        assert not s.runtime._active_watch_items

    asyncio.run(run())
