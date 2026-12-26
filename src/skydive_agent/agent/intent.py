"""Small, deterministic intent guards for the desktop session."""
from __future__ import annotations

import re

_END = " \t\r\n。，！？,.!?…~～、"
_STOP = re.compile(
    r"(?:请|你|帮我|给我|先|马上|立即|赶紧|快)*(?:停|停停|停停停|停止|停下|停一下|暂停|别动|别再动|"
    r"别操作|不要操作|不用继续|不要继续|取消任务|取消操作|算了|到此为止)"
    r"(?:一下|来|吧|了|当前任务|操作|执行|工作|任务|鼠标)*|(?:please )?(?:stop|cancel task|stop now)",
    re.I,
)
# Only unambiguous checks. A polite action request like “帮我打开 Excel 好吗？”
# must not become read-only just because it ends in a question mark.
_CHECK = re.compile(
    r"(?:为什么|为啥|怎么|如何|什么是|哪里|哪儿|现在是什么|这是什么|这什么|请问(?:怎么|如何|为什么))"
    r"|(?:完成|改好|修好|修改好|弄好|做完|做好|算完|算好|结束|成功|处理好|对齐|保存|发送|打开|关掉|关闭)"
    r"(?:了没(?:有)?|了吗|没(?:有)?[啊呢呀]?$)"
    r"|(?:是多少|有多少|有没有问题|对不对|是否正确|对吗|在哪[里儿]?|什么情况|进度如何|还要多久|怎么样)[啊呢呀了]?$"
    r"|(?:你)?(?:会|可以|能)做吗$"
    r"|(?:只|仅)(?:要|需|用)?(?:回答|告诉我|看一下|检查|解释|说明)"
    r"|(?:不要|别|禁止)(?:再|做任何|进行任何)?(?:操作|动鼠标|修改任何|改动任何|动电脑)"
    r"|^(?:what(?:'s| is) (?:the )?(?:status|progress)|are you done|is it done|how do (?:i|you)\b|why\b)",
    re.I,
)
# Payloads inside quotes and literal dictation are not instructions.
_LITERAL = re.compile(r'“[^”]*”|「[^」]*」|"[^"]*"|『[^』]*』')
_DICTATE = re.compile(r"^(?:请|帮我|给我|你|在[^，。]{1,16}里)*(?:输入|写入|写下|填入|键入|搜索|翻译|回复|发送|type\b|search\b)", re.I)


def is_stop_request(text: str) -> bool:
    return text.strip(_END) == "不" or bool(_STOP.fullmatch(text.strip(_END)))


def answer_only(text: str) -> bool:
    text = _LITERAL.sub("", text).strip(_END)
    if _DICTATE.match(text) and not re.search(r"(?:发送|打开|保存)(?:了没(?:有)?|了吗)$", text):
        return False
    # Explicit follow-up requests take precedence over a preceding question.
    if re.search(r"[，,。？?]\s*(?:请|再|然后|帮我|给我|现在)*(?:打开|创建|改成|修改|修正|调整|补上|恢复|继续|做个|删除|换成)", text):
        return False
    if re.fullmatch(r"(?:请|你|先|千万)*(?:不要|别|不用|禁止)(?:再)?(?:打开|关掉|关闭|发送|删除|保存|改动|修改|清空|提交|点击|付款)[^，,。！？!?]*", text):
        return True
    return bool(_CHECK.search(text))


def voice_clarification(text: str) -> str:
    """Ask instead of rewriting a valid store name into a spreadsheet command."""
    if re.fullmatch(r"(?:数据|这些数据|表格)?(?:都|请|要|需要|帮我)*分店(?:显示|展示)", text.strip(_END)):
        return "你是说把数据分到不同列，还是按门店分别显示？请说“分列显示”或“按门店显示”。"
    return ""
