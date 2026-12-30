"""Single-turn instruction analysis with local authority over edits and literals."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import re
import time

from ..types import ActionCommand

_RULES = """整理桌面指令，只返回一个 JSON 对象。提取原文，不要执行、扩写或新增动作。
格式 {"steps":["用户原话中按顺序的操作片段"],"target":"目标字段或对象","value":"要写入的原文","check":"field|visible|state|answer"}。
steps 按顺序覆盖整句，只可省略标点和空格，保留否定和条件。target、value 必须原样摘录，无则空字符串。
修改字段值用 field，查询用 answer，切换状态用 state，其他用 visible。"""
_CHECKS = {"field": "回读原输入框的完整内容", "visible": "核对界面中的目标结果",
           "state": "读回控件或应用的实际状态", "answer": "只回答，不操作"}
_FIELD = re.compile(
    r"(?:还没有改[，,]?|是改|麻烦|请|你|就|帮我|把|将|这个|当前|现在)*"
    r"(?P<name>[\w]{1,16})"
    r"[，,]?\s*(?:修改为|改为|改成|设置为|换成)\s*"
    r'(?:“([^”\r\n]+)”|「([^」\r\n]+)」|"([^"\r\n]+)"|([^，,。；;？！!?“”「」"\r\n\t]{1,96}))'
)


@dataclass(frozen=True)
class FieldEdit:
    names: tuple[str, ...]
    value: str


def field_edit(goal, source, guidance=""):
    m = _FIELD.fullmatch(goal.strip().rstrip("。"))
    if not m:
        return None
    name = m["name"].replace("的名称", "名称")
    if name == "名称":
        return None
    if re.search(r"不|别|没有|如果|除非|禁止|取消|文件|应用|窗口|重命名|表格|工作簿|工作表|密码|密钥|验证码", name):
        return None
    value = next(x for x in m.groups()[1:] if x is not None)
    if not value.strip() or (m[5] and re.search(
            r"然后|接着|并且|之后|再(?:点|打开|保存|提交)|并(?:点|保存|提交|打开)|不要|可以吗|对吗|[吗呢吧]$", value)):
        return None
    # Extend beyond built-in labels only when the model identifies both literal
    # spans and the entire utterance independently matches a single edit.
    plan = json.loads(guidance) if guidance else {}
    if (plan.get("核对") == _CHECKS["field"] and plan.get("目标原文") == m["name"]
            and plan.get("内容原文") == value):
        name = plan["目标原文"].replace("的名称", "名称")
    elif not (name.endswith("名称") or name in {"标题", "备注", "姓名", "用户名", "部门", "填写提示"}):
        return None
    names = (name,)
    if source == "voice" and name in ("空间名称", "空件名称"):
        names += ("控件名称",)
    return FieldEdit(names, value)


def validate(raw, goal):
    """Only source spans in order and allowlisted verification hints reach the planner."""
    obj = json.loads(raw)
    if not isinstance(obj, dict) or not isinstance(obj.get("check"), str) or obj["check"] not in _CHECKS:
        return ""
    steps = obj.get("steps")
    if not isinstance(steps, list) or not 1 <= len(steps) <= 6:
        return ""
    offset = 0
    for span in steps:
        if not isinstance(span, str) or not span or len(span) > 180:
            return ""
        pos = goal.find(span, offset)
        if pos == -1 or re.search(r"\w", goal[offset:pos]):
            return ""
        offset = pos + len(span)
    for key in ("target", "value"):
        if not isinstance(obj.get(key), str) or obj[key] not in goal:
            return ""
    if re.search(r"\w", goal[offset:]):
        return ""
    hint = {"核对": _CHECKS[obj["check"]]}
    if obj["target"] and len(obj["target"]) <= 64:
        hint["目标原文"] = obj["target"]
    if obj["value"] and len(obj["value"]) <= 96:
        hint["内容原文"] = obj["value"]
    if len(steps) > 1:
        hint["步骤原文"] = steps
    return json.dumps(hint, ensure_ascii=False)


async def organize(rt, goal):
    if not rt.native_drive or not hasattr(rt.llm, "organize_instruction") or len(goal) > 1600:
        return ""
    await rt._emit("task.objective", stage="DeepSeek 整理指令", objective="核对目标、原文和完成条件")
    started = time.perf_counter()
    hint = ""
    try:
        raw, usage = await asyncio.wait_for(rt.llm.organize_instruction(
            [{"role": "system", "content": _RULES}, {"role": "user", "content": goal}]), 3.2)
        rt.memory.record_usage(usage)
        hint = validate(raw, goal)
    except Exception:
        # Invalid output, loss of connectivity or a timeout cannot authorize a new action.
        pass
    rt.history._append_event("instruction_check", accepted=bool(hint),
                             elapsed_ms=round((time.perf_counter()-started)*1000, 1))
    return hint


async def replace_field(rt, goal, edit):
    """Re-locate after a pre-dispatch refusal. No retry after an ambiguous write."""
    success = False
    label = edit.names[0]
    reason = "field_not_found"
    window = None
    try:
        for attempt in range(2):
            await rt._resume_event.wait()
            await rt._emit("task.objective", step=1, stage="核对字段名称和输入框" if not attempt else "重新截图定位字段",
                           objective="仅替换指定字段，不提交表单")
            start = time.time()
            frame = await rt._fresh_frame_provider(rt._frame_seq+1, inspect_fields=list(edit.names))
            if not frame or frame.ts <= start or not frame.front_window:
                reason = "missing_focus_frame"
                break
            if window and window != (frame.front_app, frame.front_window):
                reason = "window_changed"
                break
            window = frame.front_app, frame.front_window
            frame = rt._store_captured_frame(frame, "field_target")
            hits = [r for r in frame.regions if r.label in edit.names and r.role == "AXTextField"
                    and r.enabled and r.source == "ax" and r.field_token]
            if len(hits) != 1:
                continue
            hit, label = hits[0], hits[0].label
            await rt._emit("task.objective", step=2, stage="替换并读回字段", objective=f"目标字段 · {label}")
            await rt._resume_event.wait()
            if rt._cancel_event.is_set():
                raise asyncio.CancelledError
            cmd = ActionCommand("type", dict(text=edit.value, field_token=hit.field_token),
                                "type " + json.dumps(edit.value, ensure_ascii=False))
            result = await rt.executor.execute(cmd, frame)
            reason = result.error or "input_unconfirmed"
            success = result.ok and result.input_verified and not result.simulated
            rt.history._append_event("desktop_check", step=2, method="field", observed=success, objective=success,
                                     check_ms=round(result.elapsed_ms, 1), error=None if success else reason.split(":")[0])
            if success or reason not in ("target_changed", "field_not_found", "desktop_reassigned"):
                break
        if success:
            message = f"已核实「{label}」为「{edit.value}」，未提交表单。"
        elif reason in ("field_not_found", "target_changed", "desktop_reassigned"):
            message = f"未能唯一定位「{label}」对应的输入框，未写入。"
        elif reason in ("input_focus_changed", "field_selection_failed", "window_changed", "foreground_changed"):
            message = "原输入框焦点或选区已变化，未写入。"
        elif reason == "missing_focus_frame":
            message = "未能及时取得前台窗口的字段信息，未写入。"
        elif reason.startswith("clipboard_"):
            message = "剪贴板状态已变化，未写入。"
        else:
            await rt._capture_post_action_frame("field_unconfirmed", fresh_after=time.time(), inspect_text=True)
            message = f"未能回读「{label}」的目标值，已暂停，避免重复写入。"
        rt.memory.append_user(goal, frame=None, tag="field_request")
        rt.memory.append_assistant(message, tag="field_result")
        await rt.executor.execute(ActionCommand("say", {"text": message}, "say"), None)
        report = dict(status="completed" if success else "paused", goal=goal, total_steps=2, local=True)
        await rt._emit("task.completed", **report)
        return report
    except Exception as exc:
        await rt._emit("error", stage="field", message=type(exc).__name__, goal=goal)
        return dict(status="error", goal=goal, total_steps=1, local=True)
    finally:
        rt._state, rt._current_goal = "idle", None
        rt.last_action_finished_at = time.monotonic()
