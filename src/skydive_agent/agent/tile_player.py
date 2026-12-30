"""Run a bounded local pair loop using the existing task and cursor controllers."""
from __future__ import annotations

import asyncio
import inspect
import logging
import re
import time
from typing import TYPE_CHECKING

from ..audio.asr_lexicon import pinyin_cost
from ..types import ActionCommand, ScreenFrame
from .intent import answer_only
from .tile_board import Board, free_slots, recognition_problem, recognize

if TYPE_CHECKING:
    from .runtime import SkyDiveRuntime


MAHJONG_APP = "com.macosx.1bsyl.mahjong"


def tile_resume(text: str) -> bool:
    """Context-dependent continuation only. No questions, dictation or other objectives."""
    return bool(re.fullmatch(
        r"(?:好|好的|嗯)?(?:(?:你)?(?:刚才|刚刚|之前)?(?:点的|点过的|选的|点击的|那两张|那一对|这两张|这一对)?"
        r"(?:应该|已经|都|是|可以)*(?:消除|消掉|消完|消了)(?:了|的|了的)?)?"
        r"(?:请|你|那|现在)*(?:可以|接着)?继续(?:吧|操作|点|往下做|下一步|消除)?(?:吧|啊)?",
        re.sub(r"[\s，,。！!]", "", text)))


# Match a complete spoken command. A single word such as “麻将” is not
# sufficient to authorize play, even if the game is in the foreground.
_SPOKEN_PLAY = re.compile(
    r"(?:啊|嗯|好的?|那|哎)*"
    r"(?:(?:我|我已经)?(?:刚才|刚刚|刚|现在)?(?:重新|新|又|重)?(?:开|换|开始)了?"
    r"(?:一|这)?(?:局|句|盘|把)(?:新的?)?(?:麻将|游戏|牌局)?)?"
    r"(?P<request>(?:现在|请|你|然后|再|开始|继续|接着|帮我|给我|跟我|执行|先|只|自动|重新)*)"
    r"(?:(?P<before>[\u4e00-\u9fff]{2})麻[将將]牌?|麻[将將](?P<after>[\u4e00-\u9fff]{2}))"
    r"(?P<count>[一二两三四五六七八九十\d]+[对组]|全部|到底)?(?:吧|啊)?"
)


def _spoken_play(text: str) -> str | None:
    match = _SPOKEN_PLAY.fullmatch(re.sub(r"[\s，,。！!]", "", text))
    if not match or not re.search(r"开始|继续|接着|帮我|给我|跟我|执行|自动|请", match["request"]):
        return None
    verb = match["before"] or match["after"]
    # Match the two syllables, including the observed xiao -> xia clipping.
    # A loose phonetic threshold could turn 删除 or 解除 into a click request.
    if verb not in ("消除", "下除", "校除", "瞎除", "笑除") and all(
            pinyin_cost(verb, word) != 0 for word in ("消除", "下除")):
        return None
    if verb == "消除" and tile_limit(text):
        return text
    action = "继续" if "继续" in match["request"] else "开始"
    return action + "消除麻将" + (match["count"] or "")


def tile_voice(text: str, *, game_active: bool) -> str:
    """Narrow corrections for spoken game commands, never rewrite dictation."""
    if re.search(r'输入|翻译|搜索|写入|发送|不要|别|[“”「」"]', text):
        return text
    if command := _spoken_play(text):
        return command
    if game_active and re.fullmatch(
            r"(?:已经消除了[，, ]*)?(?:你可以|请|你)?(?:再|重新)?看(?:一下|下)屏幕[，, ]*(?:然后)?继续操作[的吧。！]*", text):
        return "继续消除"
    if "麻将校除" in text and re.search(r"开始|帮我|继续", text):
        return text.replace("麻将校除", "麻将消除")
    if game_active and re.fullmatch(
            r"(?:你看|这|那|是|[，, ])*(?:两张|两个|一对)(?:[一二三四五六七八九1-9][条筒万萬饼]|[东西南北中发發]|白板)"
            r"(?:应该|就是|也是|都|是|可以|被|消除|的|呀|啊|[。？！?])*", text):
        return "只回答，不要操作。" + text
    if game_active and re.fullmatch(r"(?:好|[，, ]|请)*(?:继续|开始)(?:帮我|跟我|给我)?消除马甲[。！]?", text):
        return "继续消除麻将"
    return text


def tile_hint(goal: str) -> bool:
    # "局" is often transcribed as "句". A request to look never starts clicking.
    if re.fullmatch(
        r"(?:请|你|再)*(?:看一下|看看|看下|找一下)(?:(?:这|现在)是(?:一|这)?(?:局|句|盘|把)新的?"
        r"(?:麻将|游戏|牌局)?)?(?:肯定|应该|一定|还)*(?:是)?有(?:地方|牌)(?:可以|能)消除的?[吧啊]?",
        re.sub(r"[\s，,。！!？?]", "", goal)):
        return True
    return bool(re.fullmatch(
        r"(?:请|帮我|继续|找|看看|看一下|查一下)*(?:还有没有|还有哪些|哪些|哪两张|哪一对)(?:麻将牌|牌)?"
        r"(?:可以|能)(?:消除|配对)(?:的牌|的麻将|的麻将牌|牌)?[？?。]?", goal))


def tile_limit(goal: str) -> int:
    """Only explicit gameplay commands can enter the local click loop."""
    # A request to inspect the board first is one game command. Only
    # accept the entire phrase, never extract an action from a question.
    compact = re.sub(r"[\s，,。！!]", "", goal or "")
    deal = re.fullmatch(
        r"(?:好|好的)?(?:我|我已经)?(?:刚才|刚刚|刚|现在)?(?:重新|新|又)?(?:开|换|开始)了?"
        r"(?:一|这)?(?:局|句|盘|把)(?:新的?)?(?:麻将|游戏|牌局)?(?:请|你|现在|然后|帮我)*"
        r"((?:开始|继续)(?:帮我)?消除(?:麻将)?(?:[零一二两三四五六七八九十\d]+对)?(?:吧)?)", compact)
    if deal:
        return tile_limit(deal[1])
    if re.fullmatch(
        r"(?:好|好的)?(?:请|你)?(?:现在)?(?:(?:先|再)?(?:重新)?(?:识别|查看|看下|看一下|截图看下)"
        r"(?:一下)?(?:画面|屏幕|牌面|牌桌)(?:然后|再|接着)?)?(?:开始|继续)(?:帮我)?消除"
        r"(?:麻将牌?|相同的牌)?(?:吧)?", compact
    ):
        return 72
    if not goal or tile_hint(goal) or answer_only(goal) or re.search(
        r'[?？“”"「」]|不要|不能|不想|别|禁止|不用|停止|取消|暂停|输入|写入|翻译|搜索|发送|'
        r'截图|演示|能否|可以吗|吗[。！]?$|分析|失败|优化|解释|告诉|提示|开发|编写|脚本|攻略|规则|'
        r'然后|接着|之后|再打开|如果|只看|能不能|可不可以|打字|记录|介绍|测试|检查|建议|问题|需要|不玩|不消|没让|不让|没法|无法|太慢|说说|不准|为什么|请问|有没有', goal
    ):
        return 0
    text = re.sub(r'[\s，,。！!]', '', goal)
    if re.fullmatch(r"(?:好|再来|开始|试一下|继续|帮我|来)*(?:这个|这个牌局的)消除", text):
        return 72
    game = re.search(r'麻将|麻將|连连看|消除(?:类)?游戏|配对游戏|mahjong|相同的?牌|一样的?牌', text, re.I)
    action_text = re.sub(r'消除(?:类)?游戏|配对游戏', '游戏', text)
    if not (game and re.search(r'帮我玩|你来玩|玩一下|玩这个|玩麻将|继续玩|自动玩|开始玩|'
                              r'消除|配对|清掉|消掉|消一对|消完|清空牌|点掉|再玩|玩一局|玩玩|开始游戏|继续游戏', action_text)):
        if not re.fullmatch(r'(?:请|帮我|再|只|先|自动|继续|开始|用多个鼠标)*(?:消除|消掉|消|配对)(?:[一二两三四五六七八九十\d]+[对组]|全部|到底)?(?:吧)?', text):
            return 0
        if text in ('消', '消除', '配对', '消掉', '自动配对'):
            return 0
    count = re.search(r'(\d+|[一二两三四五六七八九十]+)(?:对|组)', text)
    if not count:
        return 72
    n = count[1].replace('两', '二')
    if n.isdecimal():
        return min(72, int(n[:3]))
    digits = '零一二三四五六七八九十'
    if len(n) == 1:
        return digits.index(n)
    if re.fullmatch(r'[一二三四五六七八九]?十[一二三四五六七八九]?', n):
        tens, ones = n.split("十")
        return min(72, digits.index(tens or "一") * 10 + digits.index(ones or "零"))
    return 0


class Pause(Exception):
    """A safety check stopped execution. Never fall back to inferred coordinates."""


class Reobserve(Exception):
    """A pause invalidated a proposed click before it was sent."""


class TilePlayer:
    def __init__(self, runtime: SkyDiveRuntime):
        self.rt = runtime
        self.matched = 0
        self.grid = None
        self.pitch = None
        self.deadline = time.monotonic() + 90

    async def _read(self) -> tuple[ScreenFrame, Board | None]:
        provider = self.rt._fresh_frame_provider
        if provider is None or self.rt.cfg.agent.dry_run:
            raise Pause("请开启屏幕共享和操作权限，再试一次。")
        start = time.time()
        for attempt in range(2):
            frame = provider(self.rt._frame_seq + 1)
            if inspect.isawaitable(frame):
                try:
                    frame = await asyncio.wait_for(frame, 1.5)
                except TimeoutError:
                    frame = None
            if frame and frame.ts >= start:
                break
            if not attempt:
                await self._progress("没有收到新画面，重新截图")
        else:
            raise Pause("没有收到新的屏幕画面，请检查录屏权限。")
        if self.rt.native_front_check and frame.front_app != MAHJONG_APP:
            raise Pause("请先将 Mahjong !! 切到前台，再说“继续消除”。")
        board = await asyncio.to_thread(recognize, frame, self.grid, self.pitch)
        if board is not None:
            self.grid, self.pitch = board.grid, board.pitch
        return frame, board

    async def _problem(self, frame, board):
        phase, reason = await asyncio.to_thread(recognition_problem, frame, board)
        self.rt.history.log_tile_check(phase=phase, count=len(board.occupied) if board else 0,
                                       selected=[], targets=(), matched=self.matched)
        return Pause(reason)

    async def _progress(self, stage: str):
        await self.rt._emit("tiles.progress", step=self.matched+1, stage=stage)

    async def _wait_for_resume(self):
        if self.rt._resume_event.is_set():
            return False
        start = time.monotonic()
        await self.rt._resume_event.wait()
        self.deadline += time.monotonic()-start
        return True

    async def _next(self, previous, delay, *, refit=False):
        await asyncio.sleep(delay)
        if await self._wait_for_resume():
            refit = True
        if self.rt._cancel_event.is_set():
            raise asyncio.CancelledError
        if refit:
            self.grid = self.pitch = None
        fresh, after = await self._read()
        if previous and previous.front_window and previous.front_window != fresh.front_window:
            raise Pause("游戏窗口已切换或移动，请确认后继续。")
        if previous and previous.front_app and previous.front_app != fresh.front_app:
            raise Pause("前台应用已切换，已停止点击。")
        if previous and (fresh.width, fresh.height, fresh.display_id) != (
                previous.width, previous.height, previous.display_id):
            raise Pause("屏幕已变化，已停止点击。")
        return fresh, after

    @staticmethod
    def _same_table(before: Board, after: Board) -> bool:
        return all(abs(a-b) <= 4 for a, b in zip(
            before.surface or before.bounds, after.surface or after.bounds))

    async def _click(self, frame, board, tile, cid):
        rt = self.rt
        if await self._wait_for_resume():
            raise Reobserve
        if rt._cancel_event.is_set():
            raise asyncio.CancelledError
        if time.monotonic() > self.deadline or time.time()-frame.ts > 1.2:
            raise Pause("画面已过期，请说“继续消除”。")
        x, y = board.center(tile)
        if not (0 <= x < frame.width and 0 <= y < frame.height):
            raise Pause("牌面超出屏幕，已暂停。")
        if rt.cfg.agent.coord_space != "pixel":
            x, y = round(x*1000/frame.width), round(y*1000/frame.height)
        args = dict(x=x, y=y, cursor_id=cid, tile_click=True)
        command = ActionCommand("click", args, f"@M{cid+1} click {x} {y}")
        result = await rt.executor.execute(command, frame)
        if not result.ok and result.error == "target_changed" and not rt._resume_event.is_set():
            await self._wait_for_resume()
            raise Reobserve
        if not result.ok or result.simulated:
            raise Pause("未能安全点击。请确认 Mahjong !! 在前台且已允许辅助功能。")

    async def _selection(self, frame, board, expected):
        # Never commit the second click using coordinates from before the first.
        missed = 0
        for delay in (.045, .09, .16):
            fresh, after = await self._next(frame, delay)
            if after is None or not self._same_table(board, after):
                continue
            if board.pitch is None and after.occupied != board.occupied:
                continue
            if board.pitch is not None and expected:
                # Tint can move the detected upper rim by a pixel. Only accept
                # the newly measured highlighted face at the intended location.
                highlights = after.highlighted()
                if len(highlights) == 1 and all(abs(a-b) <= 4 for a, b in zip(
                        board.center(expected[0]), after.center(highlights[0]))):
                    return fresh, after
            selected = await asyncio.to_thread(after.highlighted)
            if selected == expected:
                return fresh, after
            if expected and not selected:
                missed += 1
            # A transient highlight from the previous move can survive one
            # capture. Recheck without emitting a click while it fades.
            self.rt.history.log_tile_check(phase="selection", count=len(after.occupied),
                                           selected=selected, targets=tuple(expected), matched=self.matched)
        if missed == 3:
            # Three unchanged captures are evidence of a missed click. An
            # unexpected highlight, moved table or unreadable frame is not.
            return fresh, None
        raise Pause("没能确认选牌状态，已暂停，避免点错下一张。")

    async def _verify(self, frame: ScreenFrame, board: Board, pair):
        expected = board.occupied.difference(pair)
        stable = None
        for attempt, delay in enumerate((.085, .12, .25, .22, .32)):
            if attempt >= 3:
                # Mahjong !! can leave both accepted tiles highlighted during
                # removal. Allow that animation to finish without a third click.
                if not stable or stable.occupied != board.occupied or set(stable.highlighted()) != set(pair):
                    break
                await self._progress("两张牌已高亮，等待消除动画结束")
            # Inconsistent observations invalidate the previous optical fit.
            # Re-estimate from a new frame before validating either result.
            refit = board.pitch is None and attempt > 0 and (stable is None or len(stable.occupied) % 2
                                     or stable.occupied != board.occupied)
            fresh, after = await self._next(frame, delay, refit=refit)
            if not after:
                continue
            if not self._same_table(board, after):
                raise Pause("牌桌位置已变化，请重新开始。")
            if board.pitch is not None:
                if stable and await asyncio.to_thread(after.exposed_removed, board, stable, pair):
                    return fresh, after, True
                stable = after
                await self._progress("正在确认两张牌是否消失")
                continue
            if after.pitch is not None:
                # A visible subset cannot prove a change in the total count.
                stable = None
                continue
            if after.occupied == expected and not after.highlighted():
                return fresh, after, True
            # A full reshuffle may refill both clicked positions.
            if stable and after.stable_reflow(board, stable, pair):
                return fresh, after, True
            stable = after
            await self._progress(f"重看牌面 · 预期 {len(expected)} 张，识别到 {len(after.occupied)} 张")
        if after and after.occupied == board.occupied and not after.highlighted():
            return fresh, after, False
        raise Pause("无法确认这对牌已消除，已停止点击。")

    @staticmethod
    def _choose(board, matches):
        if board.pitch is not None:
            # No assumptions about the height or positions of hidden tiles.
            return max(matches, key=lambda m: m[0])[1]
        free = board.free()
        def rank(item):
            score, pair = item
            remaining = board.occupied.difference(pair)
            released = free_slots(remaining) - free
            # One more ply: favour a move that leaves independent pairs
            # and exposes more choices, particularly the four tiles under the cap.
            successors = [p for _, p in matches if set(p).isdisjoint(pair)]
            future = max((len(free_slots(remaining.difference(p)) - free) for p in successors), default=0)
            return score >= .95, bool(successors or released), len(released), future, len(successors), score
        return max(matches, key=rank)[1]

    async def _play(self, limit: int) -> str:
        rt = self.rt
        await self._progress("正在本机识别牌桌")
        frame, board = await self._read()
        # Keep a physical exclusion even when refitting changes grid indices.
        excluded = []
        missed_target = None

        def tried(board, pair):
            a, b = (board.center(t) for t in pair)
            def near(p, q):
                return max(abs(p[0]-q[0]), abs(p[1]-q[1])) <= 6
            if missed_target and (near(a, missed_target) or near(b, missed_target)):
                return True
            return any((near(a, x) and near(b, y)) or (near(a, y) and near(b, x)) for x, y in excluded)

        deselected = False
        while self.matched < limit:
            selected, matches = [], []
            for attempt, delay in enumerate((0, .12, .25)):
                if attempt:
                    await self._progress(f"已消 {self.matched} 对 · 暂停点击，重新截图规划 {attempt}/2")
                    frame, board = await self._next(frame, delay, refit=attempt == 2)
                if not board or not board.playable():
                    continue
                selected, choices = await asyncio.to_thread(board.candidates, refine=bool(attempt))
                matches = [m for m in choices if not tried(board, m[1])]
                if matches:
                    break
            if not board or not board.playable():
                raise await self._problem(frame, board)
            if not matches:
                rt.history.log_tile_check(phase="no_pair", count=len(board.occupied),
                                          selected=selected, targets=(), matched=self.matched)
                if len(selected) == 1 and not deselected:
                    _, others = await asyncio.to_thread(board.candidates, refine=True, ignore_selection=True)
                    if any(selected[0] not in pair and not tried(board, pair) for _, pair in others):
                        await self._progress("当前选牌没有配对，取消选中并重新找牌")
                        await self._click(frame, board, selected[0], 0)
                        frame, board = await self._selection(frame, board, [])
                        deselected = True
                        continue
                if choices:
                    raise Pause("剩余候选都涉及刚才未生效的点击，已暂停，避免重复操作。")
                if selected:
                    raise Pause("当前高亮牌没有确认到可用配对，已暂停。")
                if board.pitch is not None:
                    raise Pause(f"重新截图后只能确认 {len(board.free())} 张牌的可用侧边，"
                                "其中未找到配对。其他牌的遮挡关系还不确定。")
                raise Pause(f"重新截图后识别到 {len(board.free())} 张可选牌，逐一对齐后仍未确认有相同牌面。")
            pair = self._choose(board, matches)
            rt.history.log_tile_check(phase="plan", count=len(board.occupied),
                                      selected=selected, targets=pair, matched=self.matched)
            arb = self.rt.cursor_arbiter
            count = len(arb._cursors) if arb.enabled else 1
            first, second = (self.matched*2) % count, (self.matched*2+1) % count
            names = f"M{second+1}" if selected else f"M{first+1} → M{second+1}"
            await self._progress(f"已消 {self.matched} 对 · {names}")
            if not selected:
                await self._click(frame, board, pair[0], first)
                if board.pitch is not None or rt.native_front_check or rt.cfg.agent.verify_each_action:
                    previous = board
                    frame, board = await self._selection(frame, board, [pair[0]])
                    if board is None:
                        if missed_target is not None:
                            raise Pause("两个不同目标均未选中，已暂停检查点击权限。")
                        missed_target = previous.center(pair[0])
                        await self._progress("未选中，停止点击并重新查找其他目标")
                        frame, board = await self._next(frame, .15, refit=True)
                        if (not board or not self._same_table(previous, board)
                                or len(previous.occupied) != len(board.occupied) or board.highlighted()):
                            raise Pause("选牌结果不确定，已暂停。")
                        continue
                    _, now = await asyncio.to_thread(board.candidates, refine=True)
                    if board.pitch is not None:
                        # The second click is always derived from this new capture.
                        now = [m for m in now if not tried(board, m[1])]
                        if not now:
                            continue
                        pair = self._choose(board, now)
                    elif pair not in [p for _, p in now]:
                        strong = any(p == pair and score >= .95 for score, p in matches)
                        if not strong or not board.unchanged_partner(previous, pair):
                            continue
            await self._click(frame, board, pair[1], second)
            await self._progress(f"已消 {self.matched} 对 · 查看两张牌是否消失")
            attempted = tuple(board.center(t) for t in pair)
            frame, board, confirmed = await self._verify(frame, board, pair)
            if not confirmed:
                excluded.append(attempted)
                rt.history.log_tile_check(phase="replan", count=len(board.occupied),
                                          selected=[], targets=pair, matched=self.matched)
                await self._progress("排除无效配对，重新截图查找其他牌")
                frame, board = await self._next(frame, .15, refit=True)
                if len(excluded) >= 2:
                    raise Pause("两组点击后牌面均未变化，已暂停。")
                continue
            excluded.clear()
            missed_target = None
            deselected = False
            self.matched += 1
            if not board.occupied:
                return "牌桌上已看不到剩余牌。"
        return ""

    async def _hint(self) -> str:
        await self._progress("本机查找可消除的牌")
        frame, board = await self._read()
        for attempt in range(3):
            if attempt:
                frame, board = await self._next(frame, .12, refit=attempt == 2)
            if not board or not board.playable():
                continue
            selected, matches = await asyncio.to_thread(board.candidates, refine=bool(attempt))
            if not matches:
                continue
            pair = self._choose(board, matches)
            x, y = board.center(pair[0])
            u, v = board.center(pair[1])
            if selected:
                return f"已有一张选中。另一张的屏幕坐标约为（{u}, {v}），未执行点击。"
            return f"找到一对，屏幕坐标约为（{x}, {y}）和（{u}, {v}），未执行点击。"
        if not board or not board.playable():
            raise await self._problem(frame, board)
        raise Pause("暂时无法确认有可配对的牌，未执行点击。")

    async def run(self, goal: str, source: str, limit: int) -> dict:
        rt = self.rt
        try:
            rt._tasks_processed += 1
            await rt._emit("task.started", goal=goal, source=source)
            try:
                while True:
                    try:
                        reason = await self._play(limit) if limit else await self._hint()
                        break
                    except Reobserve:
                        self.grid = self.pitch = None
                        await self._progress("已恢复，重新识别选牌和可消除目标")
                status = "completed"
            except Pause as exc:
                status, reason = "paused", str(exc)
            except Exception:
                logging.getLogger(__name__).exception("Local tile recognition stopped")
                status, reason = "error", "本机识别中断，已停止点击。"
            message = f"已确认消除 {self.matched} 对。{reason}" if limit else reason
            reply = ActionCommand("say", {"text": message}, f'say "{message}"')
            outcome = await rt.executor.execute(reply, None)
            rt.history.log_actions(self.matched, reply.raw, [outcome])
            await rt._emit("assistant.reply", step=self.matched, source="local", text=message)
            result = dict(status=status, goal=goal, total_steps=self.matched, local=True)
            await rt._emit("task.completed", **result)
            return result
        finally:
            rt.last_action_finished_at = time.monotonic()
            rt._state = "idle"
            rt._current_goal = None

