"""Offline tests. Synthetic pixels, fake capture and fake wire replies only."""
import asyncio
from io import BytesIO
from unittest.mock import AsyncMock

import numpy as np
from PIL import Image

from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.agent.tile_board import SLOTS, free_slots, origin, recognize
from skydive_agent.agent.tile_player import tile_limit
from skydive_agent.api.skydive_session import SkydiveAppSession
from skydive_agent.audio.asr import MockASR
from skydive_agent.config import AppConfig, VADConfig
from skydive_agent.types import ScreenFrame


A, B, C, D = (0, 0, 0), (0, 11, 0), (0, 0, 7), (0, 11, 7)


def frame(slots, selected=None, dx=0, display=1):
    pixels = np.full((486, 690, 3), (220, 180, 120), dtype=np.uint8)
    for t in slots:
        x, y = origin(t)
        patch = pixels[y:y+54, x:x+42]
        highlighted = t in selected if isinstance(selected, set) else t == selected
        patch[:] = (236, 235, 201) if highlighted else (236, 236, 236)
        patch[:3] = 255
        patch[-4:] = 60
        col = {A: 10, B: 10, C: 24, D: 24}.get(t, 17)
        patch[6:42, col:col+5] = 20
    if dx:
        pixels[:, :dx] = 0
    buf = BytesIO()
    Image.fromarray(pixels).save(buf, "PNG")
    return ScreenFrame(buf.getvalue(), 690, 486, display_id=display)


def test_explicit_game_requests_only():
    for goal in ("帮我玩一下这个桌面上的麻将连连看", "帮我玩这个消除游戏", "用多个鼠标消除相同的牌",
                 "你来玩这个麻将游戏", "继续消除", "帮我消除麻将"):
        assert tile_limit(goal) == 72
    assert tile_limit("开始消除游戏") == 72
    assert tile_limit("只消除一对") == 1
    assert tile_limit("消除十二对") == 12
    assert tile_limit("帮我消除两对") == 2
    for goal in ("不要玩麻将", "怎么消除麻将", "帮我搜索麻将消除", "自动配对", "截图里哪个能消除",
                 "写入“继续消除”", "麻将消除游戏", "这个消除游戏太慢了", "帮我玩麻将可以吗？", "消除背景噪声"):
        assert not tile_limit(goal)


def test_geometry_and_image_matching():
    assert len(set(SLOTS)) == 144
    full = free_slots(set(SLOTS))
    assert (4, 5.5, 3.5) in full and (3, 5, 3) not in full
    assert (0, 0, 3) not in full and (0, 0, 4) not in full
    assert A in full and (0, 1, 0) not in full
    board = recognize(frame([A, B, C, D]))
    assert board.occupied == {A, B, C, D}
    assert {pair for _, pair in board.candidates()[1]} == {(A, B), (C, D)}
    chosen, pairs = recognize(frame([A, B, C, D], selected=B)).candidates()
    assert chosen == [B] and [pair for _, pair in pairs] == [(B, A)]
    assert not recognize(frame([A, C])).candidates()[1]


class Offline:
    last_ttft_ms = None

    def __init__(self):
        self.stream_fast_action = AsyncMock(side_effect=AssertionError("unexpected model call"))


def session(tmp_path, frames):
    cfg = AppConfig(vad=VADConfig(backend="energy"))
    cfg.context.runs_dir = str(tmp_path)
    cfg.agent.device_target = "macos"
    cfg.agent.workflow_cache_enabled = False
    cfg.agent.dry_run = False
    base = SkyDiveRuntime(cfg, llm=Offline(), asr=MockASR())
    s = SkydiveAppSession(None, base)
    s.client_capabilities = {"tile_click", "fresh_frame", "virtual_cursor"}
    s.display_id = 1
    s.mode = "drive"
    s.emit = AsyncMock()
    s.request_cmd = AsyncMock(return_value={"ok": True})

    def supply(seq):
        s.latest_app_frame = frames.pop(0)() if len(frames) > 1 else frames[0]()
        return s.latest_app_frame

    s.runtime._fresh_frame_provider = AsyncMock(side_effect=supply)
    return s


async def play(s, goal="继续消除"):
    await s._start_task(goal, source="voice")
    result = await asyncio.wait_for(s.runtime._active_task, 4)
    assert result["local"] and s.runtime.is_idle
    s.runtime.llm.stream_fast_action.assert_not_called()
    return result, [call.args[1] for call in s.request_cmd.await_args_list]


def test_rotate_two_pairs_without_a_model_or_intermediate_screen_check(tmp_path):
    async def run():
        s = session(tmp_path, [lambda: frame([A, B, C, D]), lambda: frame([A, B]), lambda: frame([])])
        result, clicks = await play(s)
        assert result["status"] == "completed" and result["total_steps"] == 2
        assert [c["cursor_id"] for c in clicks] == [0, 1, 2, 3]
        assert all(c["tile_click"] for c in clicks)
        assert len({c["line"] for c in clicks}) == 4
        assert s.runtime._fresh_frame_provider.await_count == 3
        assert any("已消 1 对" in c.kwargs.get("stage", "") for c in s.emit.await_args_list)
    asyncio.run(run())


def test_preselected_and_no_repeat_if_nothing_changes(tmp_path):
    async def run():
        s = session(tmp_path, [lambda: frame([A, B], selected=B)])
        result, clicks = await play(s)
        assert result["status"] == "paused" and result["total_steps"] == 0
        assert [c["line"] for c in clicks] == ["click 93 59"]
        assert s.runtime._fresh_frame_provider.await_count == 4
    asyncio.run(run())


def test_bad_state_never_starts_next_pair(tmp_path):
    async def run():
        for after in [lambda: frame([A, B], display=2), lambda: frame([A, B], dx=10),
                      lambda: frame([A, B, C]), lambda: frame([C, D])]:
            s = session(tmp_path, [lambda: frame([A, B, C, D]), after])
            result, clicks = await play(s)
            assert result["status"] == "paused" and result["total_steps"] == 0 and len(clicks) == 2
        s = session(tmp_path, [lambda: frame([A, B])])
        s.request_cmd.return_value = {"ok": False, "error": "tile_target_changed"}
        result, clicks = await play(s)
        assert result["status"] == "paused" and len(clicks) == 1
        s.client_capabilities.clear()
        s.request_cmd.reset_mock()
        result, clicks = await play(s)
        assert result["status"] == "paused" and not clicks
    asyncio.run(run())


def test_escape_cancels_between_clicks(tmp_path):
    async def run():
        s = session(tmp_path, [lambda: frame([A, B])])
        started = asyncio.Event()

        async def block(*args, **kwargs):
            started.set()
            await asyncio.Event().wait()

        s.request_cmd.side_effect = block
        await s._start_task("帮我消除麻将", source="voice")
        await asyncio.wait_for(started.wait(), 2)
        await s.runtime.stop_current(reason="user_esc")
        assert s.runtime.is_idle and s.request_cmd.await_count == 1
    asyncio.run(run())



def test_nonstandard_rows_and_new_positions():
    slots = [(0, c, 1.5) for c in (.5, 1.5, 2.5, 6.5)]
    board = recognize(frame(slots))
    assert len(board.occupied) == 4
    assert len(board.free()) == 3
    assert board.center((-1, 93, 113)) == (114, 140)
    assert (-1, 135, 113) not in board.free()


def test_rescan_and_confirm_each_tile_before_clicking_next(tmp_path):
    async def run():
        frames = [
            lambda: frame([A, C]),  # no matches yet
            lambda: frame([A, B, C, D]),
            lambda: frame([A, B, C, D], selected=C),
            lambda: frame([A, B]), lambda: frame([A, B], selected=A), lambda: frame([]),
        ]
        s = session(tmp_path, frames)
        s.runtime.cfg.agent.verify_each_action = True
        result, clicks = await play(s)
        assert result["total_steps"] == 2
        assert [c["cursor_id"] for c in clicks] == [0, 1, 2, 3]
        assert s.runtime._fresh_frame_provider.await_count == 6
    asyncio.run(run())


def test_wrong_selection_does_not_receive_a_second_click(tmp_path):
    async def run():
        s = session(tmp_path, [lambda: frame([A, B]), lambda: frame([A, B], selected=B)])
        s.runtime.cfg.agent.verify_each_action = True
        result, clicks = await play(s)
        assert result["status"] == "paused" and len(clicks) == 1
    asyncio.run(run())


def test_reflow_requires_stable_rescan_and_replans(tmp_path):
    async def run():
        rearranged = [(0, .5, 1.5), (0, 6.5, 1.5)]
        s = session(tmp_path, [lambda: frame([A, B, C, D]), lambda: frame(rearranged),
                               lambda: frame(rearranged), lambda: frame([])])
        result, clicks = await play(s)
        assert result["total_steps"] == 2
        assert [c["line"] for c in clicks[2:]] == ["click 114 140", "click 366 140"]
    asyncio.run(run())


def test_stuck_highlight_can_be_cleared_only_when_another_pair_exists(tmp_path):
    async def run():
        tiles = [A, C, D, (0, 1, 0)]
        # Make A a singleton, with a separate legal pair in the lower row.
        s = session(tmp_path, [lambda: frame(tiles, selected=A)] * 3 +
                    [lambda: frame(tiles), lambda: frame([A, (0, 1, 0)])])
        result, clicks = await play(s, "只消除一对")
        assert clicks[0]["line"] == "click 93 59"
        assert result["total_steps"] == 1
    asyncio.run(run())



def test_highlight_from_upper_tile_does_not_select_lower_neighbour():
    from skydive_agent.agent.tile_board import Board

    lower, left, right = (1, 4, 4), (3, 5, 4), (3, 6, 4)
    pixels = np.full((486, 690, 3), (220, 180, 120), dtype=np.float32)
    for tile in (lower, left, right):
        x, y = origin(tile)
        face = pixels[y:y+54, x:x+42]
        face[:] = (236, 235, 201) if tile == left else (236, 236, 236)
        face[7:42, 14:21] = 20
        if tile == lower:
            face[12:36, 6:14] = (247, 182, 130)
    board = Board((0, 0, 690, 486), {lower, left, right}, pixels)
    assert board.highlighted() == [left]
    selected, matches = board.candidates()
    assert selected == [left] and [pair for _, pair in matches] == [(left, right)]


def test_zoom_registration_from_rims():
    from skydive_agent.agent.tile_board import _fit_grid

    pixels = np.zeros((486, 690, 3), dtype=np.float32)
    for tile in SLOTS:
        x, y = origin(tile)
        x = round(345+(x+21-345)*1.067)
        y = round(243+(y+1-243)*1.067-3)
        pixels[y:y+2, x-20:x+20] = 254
    scale, offset = _fit_grid(pixels)
    assert abs(scale-1.067) < .01 and abs(offset+3) <= 1


def test_game_voice_and_hint_are_scoped(tmp_path):
    from skydive_agent.agent.tile_player import tile_voice, tile_hint
    assert tile_hint('还有哪些牌可以消除？')
    from skydive_agent.agent.intent import answer_only

    phrase = "好，继续跟我消除马甲"
    assert tile_voice(phrase, game_active=False) == phrase
    assert tile_limit(tile_voice(phrase, game_active=True)) == 72
    assert tile_limit(tile_voice("现在已经开始重新这个麻将校除的，你现在开始帮我完成这个游戏", game_active=True))
    assert tile_voice("输入麻将校除", game_active=True) == "输入麻将校除"
    assert answer_only(tile_voice("你看这两个北就是可以被消除的呀", game_active=True))

    async def run():
        s = session(tmp_path, [lambda: frame([A, B], selected=A)])
        result, clicks = await play(s, "继续找还有没有可以消除的牌")
        assert not clicks and result["status"] == "completed" and result["total_steps"] == 0
    asyncio.run(run())


def scattered(cards, selected=None):
    """An offline geometry fixture. Symbols and positions vary independently."""
    pixels = np.full((486, 690, 3), (220, 180, 120), dtype=np.uint8)
    for (x, y), symbol in cards.items():
        patch = pixels[y:y+54, x:x+42]
        patch[:] = (236, 235, 201) if (x, y) == selected else (236, 236, 236)
        patch[:3] = 255
        patch[-4:] = 60
        # Four easily separable abstract marks with the same size.
        col = 7 + symbol*7
        patch[6:42, col:col+5] = 20
    buf = BytesIO()
    Image.fromarray(pixels).save(buf, "PNG")
    return ScreenFrame(buf.getvalue(), 690, 486, display_id=1)


def random_cards(rng, count=8):
    # Deliberately avoid the alignment and spacing of the standard board.
    spots = [(int(rng.integers(30, 94))+142*(i%4),
              int(rng.integers(33, 145))+220*(i//4)) for i in range(count)]
    return dict(zip(spots, rng.permutation(np.arange(count)//2).tolist()))


def test_random_coordinates_and_symbols_are_rediscovered():
    rng = np.random.default_rng(250)
    for _ in range(16):
        cards = random_cards(rng)
        board = recognize(scattered(cards))
        assert len(board.occupied) == len(cards)
        _, matches = board.candidates()
        assert len(matches) == 4
        for _, (first, second) in matches:
            assert first != second
            assert cards[origin(first)] == cards[origin(second)]


def test_random_reshuffle_after_every_pair_with_real_recognition(tmp_path):
    """Closed loop with no fixed sequence, known click positions or prerecorded screen order."""
    async def run():
        rng = np.random.default_rng(321)
        cards = random_cards(rng)
        selected = None
        s = session(tmp_path, [])
        s.runtime.cfg.agent.verify_each_action = True

        def supply(seq):
            s.latest_app_frame = scattered(cards, selected)
            return s.latest_app_frame

        async def click(cmd_id, item, **kw):
            nonlocal selected, cards
            point = (item["target"]["x"]-21, item["target"]["y"]-27)
            assert point in cards
            if selected is None:
                selected = point
            else:
                assert point != selected and cards[point] == cards[selected]
                remaining = [v for k, v in cards.items() if k not in (selected, point)]
                selected = None
                # Keep the remaining symbols, but redraw them at new random positions.
                positions = random_cards(rng, len(remaining))
                cards = dict(zip(positions, rng.permutation(remaining).tolist()))
            return {"ok": True}

        s.runtime._fresh_frame_provider = AsyncMock(side_effect=supply)
        s.request_cmd = AsyncMock(side_effect=click)
        result, clicks = await play(s)
        assert result["total_steps"] == 4 and len(clicks) == 8
        assert result["status"] == "completed" and not cards
    asyncio.run(run())


def test_refilled_positions_require_new_faces_and_stable_observations():
    rng = np.random.default_rng(42)
    cards = random_cards(rng)
    before = recognize(scattered(cards))
    pair = before.candidates()[1][0][1]
    first, second = map(origin, pair)
    value = cards[first]
    replacements = {k: v for k, v in cards.items() if v != (value+1) % 4}
    replacements.update({first: (value+1) % 4, second: (value+1) % 4})
    after = recognize(scattered(replacements))
    assert after.stable_reflow(before, after, pair)
    unchanged = recognize(scattered({**replacements, first: value, second: value}))
    assert not unchanged.stable_reflow(before, unchanged, pair)


def stack_frame(heights, scale, offset, selected=None):
    pixels = np.full((486, 690, 3), (220, 180, 120), dtype=np.uint8)
    for (col, row), height in sorted(heights.items(), key=lambda item: item[1]):
        x, y = origin((height-1, col, row))
        x, y = round(x*scale + offset[0]), round(y*scale + offset[1])
        face = pixels[y:y+round(54*scale), x:x+round(42*scale)]
        face[:] = (236, 235, 201) if (col, row) == selected else (236, 236, 236)
        face[:3, 2:-2] = 255
        face[-4:] = 60
        face[8:36, 12:18] = (20, 80, 30)
    buf = BytesIO()
    Image.fromarray(pixels).save(buf, "PNG")
    return ScreenFrame(buf.getvalue(), 690, 486, display_id=1)


def random_stacks(rng):
    heights = {(col, row): int(rng.integers(1, 5))
               for col in range(1, 11) for row in range(1, 7) if rng.random() < .63}
    if sum(heights.values()) % 2:
        heights[next(iter(heights))] += 1
    return heights


def test_random_stack_pitch_height_and_reveals():
    rng = np.random.default_rng(872)
    for _ in range(40):
        heights = random_stacks(rng)
        scale = rng.uniform(.88, 1.1)
        offset = rng.integers(-17, 13, size=2)
        board = recognize(stack_frame(heights, scale, offset))
        assert board.grid is not None and len(board.occupied) == sum(heights.values())
        expected = set()
        for (c, r), height in heights.items():
            if any(heights.get((c+side, r), 0) < height for side in (-1, 1)):
                x, y = origin((height-1, c, r))
                expected.add((round((x+21)*scale+offset[0]), round((y+27)*scale+offset[1])))
        assert len(expected) == len(board.free())
        for t in board.free():
            u, v = board.center(t)
            assert any(abs(u-x) <= 2 and abs(v-y) <= 2 for x, y in expected)

    # Reuse calibration when very few rims remain. Rediscover both the new
    # faces and the newly exposed layer even when positions have changed.
    remaining = {(2, 2): 2, (5, 5): 2}
    after = recognize(stack_frame(remaining, scale, offset, selected=(2, 2)), board.grid)
    assert len(after.occupied) == 4 and len(after.highlighted()) == 1
    revealed = recognize(stack_frame({pos: 1 for pos in remaining}, scale, offset), after.grid)
    assert revealed.occupied == after.occupied - after.free()


def test_missing_table_and_uncertain_layout_are_distinct():
    from skydive_agent.agent.tile_board import recognition_problem

    assert recognition_problem(frame([A]), recognize(frame([A])))[0] == "odd_count"
    assert recognition_problem(frame([]), recognize(frame([])))[0] == "empty"
    assert recognition_problem(frame([]), None)[0] == "layout"
    assert recognition_problem(frame([], dx=690), None)[0] == "missing_table"


def test_rescan_command_is_local_and_excludes_unchanged_pair(tmp_path):
    assert tile_limit("好，现在开始消除") == 72
    assert tile_limit("你重新识别画面，然后开始消除") == 72
    for text in ("你重新识别画面，然后开始消除吗？", "先截图然后发送", "不要重新识别画面然后开始消除",
                 "输入你重新识别画面，然后开始消除"):
        assert not tile_limit(text)

    async def run():
        # The first pair has no effect. A new scan has to choose another pair.
        same = lambda: frame([A, B, C, D])
        s = session(tmp_path, [same]*5 + [lambda: frame([C, D])])
        result, clicks = await play(s, "只消除一对")
        assert result["status"] == "completed" and result["total_steps"] == 1
        assert len({c["line"] for c in clicks}) == len(clicks) == 4
        assert any("重新截图" in c.kwargs.get("stage", "") for c in s.emit.await_args_list)

        s = session(tmp_path, [lambda: frame([A, C]), lambda: frame([A, C]),
                               lambda: frame([A, B]), lambda: frame([])])
        result, clicks = await play(s, "你重新识别画面，然后开始消除")
        assert result["total_steps"] == 1 and len(clicks) == 2
    asyncio.run(run())


def test_missed_first_click_rescans_and_uses_a_different_pair(tmp_path):
    async def run():
        same = lambda: frame([A, B, C, D])
        s = session(tmp_path, [same]*5 + [lambda: frame([A, B, C, D], selected=A), lambda: frame([C, D])])
        s.runtime.cfg.agent.verify_each_action = True
        result, clicks = await play(s, "只消除一对")
        assert result["total_steps"] == 1 and result["status"] == "completed"
        assert [c["line"] for c in clicks] == ["click 93 437", "click 93 59", "click 555 59"]
    asyncio.run(run())


def test_follow_up_resumes_only_remaining_pairs_on_a_fresh_table(tmp_path):
    from dataclasses import replace
    from skydive_agent.agent.tile_player import MAHJONG_APP, tile_resume

    phrase = "你刚才点的应该都消除的，你可以继续"
    assert tile_resume(phrase) and tile_resume("可以继续")
    for text in ("你可以继续吗？", "不要继续", "输入你可以继续", "你可以继续打开文件", "他让我继续"):
        assert not tile_resume(text)

    async def run():
        for foreground in (MAHJONG_APP, "com.apple.Mail"):
            def capture(tiles, selected=None):
                return replace(frame(tiles, selected=selected), front_app=foreground)
            tiles = [A, B, C, D]
            frames = [lambda: capture(tiles), lambda: capture(tiles, C), lambda: capture([A, B])]
            s = session(tmp_path, frames)
            s.runtime.native_front_check = True
            s.runtime.cfg.agent.verify_each_action = True
            s._task_serial = 1
            s._active_task_id = "1"
            s._tasks["1"] = dict(task_id="1", title="消除九对", state="active", notes=[])
            await s.runtime._emit("task.completed", status="paused", local=True, total_steps=8)
            s.latest_app_frame = replace(frame(tiles), front_app=MAHJONG_APP)
            result, clicks = await play(s, phrase)
            if foreground == MAHJONG_APP:
                assert result["total_steps"] == 1 and result["status"] == "completed"
                assert [c["line"] for c in clicks] == ["click 93 437", "click 555 437"]
            else:
                assert result["status"] == "paused" and not clicks
    asyncio.run(run())


def test_shadow_does_not_invent_two_layers():
    from skydive_agent.agent.tile_board import _stacked

    # A new shadow from an adjacent stack is bright but lacks a white rim.
    pixels = np.full((486, 690, 3), (220, 180, 120), dtype=np.uint8)
    for t in [(1, 4, 6), (1, 7, 2)]:
        x, y = origin(t)
        pixels[y:y+54, x:x+42] = 236
        pixels[y:y+3, x:x+42] = 255
    x, y = origin((3, 4, 6))
    pixels[y-4:y+8, x:x+42] = np.array(
        [203, 170, 176, 208, 219, 224, 231, 230, 224, 208, 184, 170], dtype=np.uint8)[:, None, None]
    board = _stacked(Image.fromarray(pixels), (0, 0, 690, 486), (1., 0., 0.))
    assert len(board.occupied) == 4 and all(t[0] == 1 for t in board.free())


def test_thin_symbols_are_aligned_before_shape_rejection():
    from skydive_agent.agent.tile_board import Board, _feature, _score, _unit

    # Sparse marks have almost no overlap after a two-pixel registration
    # error, even though the same ink is present on both cards.
    for dx, dy in [(-2, -1), (2, 1), (-3, 2), (1, -3)]:
        pixels = np.full((486, 690, 3), 236, dtype=np.float32)
        for tile, u, v in ((A, 0, 0), (B, dx, dy), (C, dx, dy)):
            x, y = origin(tile)
            face = pixels[y:y+54, x:x+42]
            for col in [9, 19, 29]:
                face[8+v:39+v, col+u:col+u+2] = (15, 112, 80)
            face[9+v:11+v, 10+u:30+u] = 20
            if tile == C:
                # A different symbol has the same head but a filled centre.
                face[16+v:36+v, 12+u:27+u] = 20
        board = Board((0, 0, 690, 486), {A, B, C}, pixels)
        a, b = (_feature(pixels, t)[0] for t in (A, B))
        assert (_unit(a[4:47, 4:36])*_unit(b[4:47, 4:36])).sum() < .64
        assert _score(a, b, 36, refine=True) > .99
        for refine in ([False, True] if max(abs(dx), abs(dy)) <= 2 else [True]):
            assert [pair for _, pair in board.candidates(refine=refine)[1]] == [(A, B)]


def irregular_frame(cards, selected=None, hidden=True):
    pixels = np.full((486, 690, 3), (220, 180, 120), dtype=np.uint8)
    if hidden:
        # A partially hidden face has no continuous rim or bottom edge.
        pixels[354:397, 188:228] = 236
    for (x, y), col in cards.items():
        pixels[y:y+60, x:x+48] = 100
        if selected == (x, y):
            # A neighbouring stack hides one edge, selection tint covers the other.
            pixels[y:y+54, x-7:x+48] = (224, 221, 171)
        face = pixels[y:y+54, x:x+42]
        face[:] = (236, 235, 201) if selected == (x, y) else 236
        face[:3, 2:-2] = 255
        face[-4:] = 60
        face[8:42, col:col+5] = (20, 80, 30)
    buf = BytesIO()
    Image.fromarray(pixels).save(buf, "PNG")
    return ScreenFrame(buf.getvalue(), 690, 486, display_id=1)


def test_new_deal_inspection_does_not_click(tmp_path):
    from skydive_agent.agent.tile_player import tile_hint

    goal = "你看一下，这是一句新的，肯定是有地方可以消除的"
    assert tile_hint(goal) and not tile_limit(goal)
    assert tile_limit("好，我重新开了一局新的游戏，开始消除") == 72
    assert tile_limit("刚换了一局，请继续消除两对") == 2
    for phrase in ("刚换了一局，请不要开始消除", "输入我刚换了一局，开始消除", "刚换了一局，开始消除吗？"):
        assert not tile_limit(phrase)

    async def run():
        cards = {(86, 80): 9, (500, 100): 9, (220, 136): 15}
        s = session(tmp_path, [lambda: irregular_frame(cards)])
        result, clicks = await play(s, goal)
        assert result["status"] == "completed" and not clicks
    asyncio.run(run())


def test_staggered_faces_follow_the_current_partner_and_revealed_pair(tmp_path):
    async def run():
        a, b, c = (86, 80), (500, 100), (401, 58)
        others = {(220, 136): 15, (310, 244): 21, (400, 292): 27}
        first = {**others, a: 9, b: 9}
        moved = {**others, a: 9, c: 9}
        revealed = {**others, a: 27, c: 15}
        # The first move uncovers two different faces in the same locations.
        # Odd visible counts do not determine the number of hidden tiles.
        board = recognize(irregular_frame(first))
        assert board.pitch and board.playable() and len(board.occupied) == 5
        s = session(tmp_path, [lambda: irregular_frame(first),
                               lambda: irregular_frame(moved, a),
                               lambda: irregular_frame(revealed),
                               lambda: irregular_frame(revealed)])
        s.runtime.cfg.agent.verify_each_action = False
        result, clicks = await play(s, "我刚换了一局，请开始消除一对")
        assert result["status"] == "completed" and result["total_steps"] == 1
        assert len(clicks) == 2
        for cmd, (x, y) in zip(clicks, [a, c]):
            assert abs(cmd["target"]["x"]-x-21) <= 3
            assert abs(cmd["target"]["y"]-y-27) <= 3
    asyncio.run(run())


def test_exposed_verification_rejects_single_change_and_whole_board_reset():
    a, b = (86, 80), (500, 100)
    others = {(220, 136): 15, (310, 244): 21, (400, 292): 27}
    before = recognize(irregular_frame({**others, a: 9, b: 9}))
    pair = before.candidates()[1][0][1]
    for cards in ({**others, a: 9}, {(367, 96): 9, (250, 153): 9}):
        after = recognize(irregular_frame(cards), pitch=before.pitch)
        assert not after.exposed_removed(before, after, pair)
    assert recognize(irregular_frame({}), pitch=before.pitch) is None
    empty = recognize(irregular_frame({}, hidden=False), pitch=before.pitch)
    assert empty is not None and not empty.occupied


def ledge_frame(x, y, *, layer=2, selected=False, blank=False, blocked=False):
    """A high face with a neighbour on the right and lower rims on the left."""
    pixels = np.full((486, 690, 3), (220, 180, 120), dtype=np.uint8)

    def draw(u, v, symbol, tint=False):
        patch = pixels[v:v+54, u:u+42]
        patch[:] = (236, 235, 201) if tint else 236
        patch[:3, 2:-2] = 255
        patch[-4:] = 90
        if symbol is not None:
            patch[8:42, symbol:symbol+5] = (20, 80, 30)

    offset = 6*layer
    for dy in (-27, 27):
        draw(x-42+offset, y+dy+offset, 21)
    if blocked:
        draw(x-42, y+27, 25)
    draw(x+42, y-27, 15)
    draw(x+42, y+27, 26)
    draw(x, y, None if blank else 9, selected)
    draw(540, 191, None if blank else 9)
    buf = BytesIO()
    Image.fromarray(pixels).save(buf, "PNG")
    return ScreenFrame(buf.getvalue(), 690, 486, display_id=1)


def test_overlooking_lower_rims_allows_pairs_but_half_row_blocks():
    rng = np.random.default_rng(81)
    for blank in (True, False):
        for layer in (1, 2, 3):
            x, y = map(int, rng.integers((95, 90), (385, 355)))
            for blocked in (True, False):
                b = recognize(ledge_frame(x, y, layer=layer, blank=blank, blocked=blocked))
                assert b is not None and b.pitch
                pairs = b.candidates()[1]
                if blocked:
                    assert not pairs
                else:
                    assert len(pairs) == 1
                    first, second = map(b.center, pairs[0][1])
                    assert abs(first[0]-x-21) <= 3 and abs(first[1]-y-27) <= 3
                    assert abs(second[0]-561) <= 3 and abs(second[1]-218) <= 3


def test_one_rim_and_full_width_neighbour_are_insufficient():
    from skydive_agent.agent.tile_board import _lower_rims_left
    p = np.full((180, 180, 3), 230, dtype=np.float32)
    p[65:68, 72:100] = 255
    assert not _lower_rims_left(p, 100, 80)
    p[119:122, 72:100] = 255
    assert _lower_rims_left(p, 100, 80)
    p[80:83, 60:98] = 255
    assert not _lower_rims_left(p, 100, 80)


def test_spoken_board_commands_route_by_sound_and_preserve_limits():
    from skydive_agent.agent.tile_player import tile_voice

    for phrase, limit in [
        ("啊，我重新开了一局，现在开始帮我下除麻将", 72),
        ("好，现在开始继续帮我校除麻将", 72),
        ("现在开始瞎除麻将", 72),
        ("啊，开始帮我笑除麻将", 72),
        ("继续帮我销出麻将三对", 3),
        ("我刚换了一局，然后帮我校除麻将两对", 2),
    ]:
        goal = tile_voice(phrase, game_active=False)
        assert tile_limit(goal) == limit
        assert tile_voice(goal, game_active=True) == goal
    for phrase in ["输入开始帮我下除麻将", "现在不要校除麻将", "帮我删除麻将",
                   "帮我解除麻将", "你能笑除麻将吗？", "继续帮我校除麻将，然后发送截图",
                   "搜索校除麻将", "帮我翻译下除麻将", "我说的是下除麻将"]:
        assert tile_voice(phrase, game_active=True) == phrase
        assert not tile_limit(phrase)


def test_new_round_voice_waits_for_animation_then_replans(tmp_path):
    from dataclasses import replace
    from skydive_agent.agent.tile_player import MAHJONG_APP

    async def run():
        tiles = [A, B, C, D]
        def capture(cards, selected=None):
            return replace(frame(cards, selected=selected), front_app=MAHJONG_APP)
        def animation():
            return capture(tiles, {C, D})
        # A prior deal must not dictate where to click. Both highlighted
        # tiles stay on screen beyond the first three verification frames.
        s = session(tmp_path, [lambda: capture(tiles), lambda: capture(tiles, C),
                               animation, animation, animation, lambda: capture([A, B]),
                               lambda: capture([A, B], A), lambda: capture([])])
        s.latest_app_frame = capture([A, B])
        s.runtime.native_front_check = True
        s.runtime.cfg.agent.verify_each_action = False
        s.runtime.cfg.agent.early_action_on_partial = True
        result = await s.runtime.submit_partial_speech("现在开始校除麻将")
        assert result["status"] == "skipped" and not s.request_cmd.await_count
        result, clicks = await play(s, "啊，我重新开了一局，现在开始帮我下除麻将")
        assert result["total_steps"] == 2 and result["status"] == "completed"
        assert [c["line"] for c in clicks] == [
            "click 93 437", "click 555 437", "click 93 59", "click 555 59"]
        assert all(c["tile_click"] for c in clicks)
        assert any("高亮" in e.kwargs.get("stage", "") for e in s.emit.await_args_list)
    asyncio.run(run())


def test_raised_right_walls_do_not_turn_a_known_board_into_partial_geometry():
    cards = [(0, column, row) for row in (0, 3, 7) for column in range(0, 12, 2)]
    raw = np.array(Image.open(BytesIO(frame(cards).jpeg_bytes)))
    for card in cards:
        x, y = origin(card)
        raw[y+5:y+49, x+42:x+46] = 197
    buf = BytesIO()
    Image.fromarray(raw).save(buf, "PNG")
    b = recognize(ScreenFrame(buf.getvalue(), 690, 486, display_id=1))
    assert b.pitch is None and b.occupied == set(cards)
