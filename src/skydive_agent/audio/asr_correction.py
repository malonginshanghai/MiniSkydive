"""Mandarin ASR post-correction tuned for desktop-command vocabulary.

SenseVoice-Small (int8) is fast but occasionally mis-recognizes short command
phrases (e.g. 点击 -> 单机). This module applies conservative, high-precision
fixes: whitespace/punctuation cleanup, ASCII app-name casing, and a curated
list of known homophone confusions for command words.
"""
from __future__ import annotations

import re
from typing import Any

# Remove spaces that speech tokens sometimes leave between Chinese characters.
_CJK = r"\u4e00-\u9fff"
_CJK_SPACE_RE = re.compile(rf"(?<=[{_CJK}])\s+(?=[{_CJK}])")

_ASCII_CANON: dict[str, str] = {
    "excel": "Excel",
    "word": "Word",
    "wps": "WPS",
    "ppt": "PPT",
    "pdf": "PDF",
    "qq": "QQ",
    "vscode": "VS Code",
    "vs code": "VS Code",
    "chrome": "Chrome",
    "safari": "Safari",
}

# (wrong, right, skip_following_prefixes): if the characters right after `wrong`
# start with any skip prefix, leave the text untouched (it is likely a real word).
_GUARDED: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("单机", "点击", ("游戏", "版", "设备", "模式", "运行")),
    ("点机", "点击", ()),
    ("点级", "点击", ()),
    ("电击", "点击", ()),
    ("双机", "双击", ("游戏",)),
    ("又击", "双击", ()),
    ("书入", "输入", ()),
    ("输人", "输入", ()),
    ("粘帖", "粘贴", ()),
    ("粘铁", "粘贴", ()),
    ("复治", "复制", ()),
    ("删出", "删除", ()),
    ("光闭", "关闭", ()),
    ("滚懂", "滚动", ()),
    ("工作标", "工作表", ("准", "题", "志", "语", "识", "签", "明", "记", "本", "记")),
    ("工作布", "工作簿", ("置", "局", "署")),
    ("工作薄", "工作簿", ()),
    ("工作部", "工作簿", ("门", "分", "件", "首")),
    ("单元各", "单元格", ()),
    ("流览器", "浏览器", ()),
    ("浏览起", "浏览器", ()),
    ("被忘录", "备忘录", ()),
    ("备望录", "备忘录", ()),
    ("计算起", "计算器", ()),
    ("记算器", "计算器", ()),
    ("非书", "飞书", ()),
    ("截突", "截图", ()),
    ("结图", "截图", ()),
    ("表各", "表格", ()),
    ("表阁", "表格", ()),
    ("新件", "新建", ()),
    ("报存", "保存", ()),
    ("保村", "保存", ()),
    ("宝存", "保存", ()),
    ("令存为", "另存为", ()),
    ("另存位", "另存为", ()),
    ("撤消", "撤销", ()),
    ("数标", "鼠标", ()),
    ("文件加", "文件夹", ("密", "载", "入", "工", "上", "到", "锁", "粗")),
    ("卓面", "桌面", ()),
    ("任物栏", "任务栏", ()),
    ("任务兰", "任务栏", ()),
    ("菜但栏", "菜单栏", ()),
    ("菜单兰", "菜单栏", ()),
    ("窗扣", "窗口", ()),
    ("最小画", "最小化", ()),
    ("最大画", "最大化", ()),
)


def _fix_confusions(text: str) -> str:
    for wrong, right, skip in _GUARDED:
        start = 0
        while True:
            idx = text.find(wrong, start)
            if idx < 0:
                break
            after = text[idx + len(wrong) : idx + len(wrong) + 2]
            if skip and any(after.startswith(p) for p in skip):
                start = idx + len(wrong)
                continue
            text = text[:idx] + right + text[idx + len(wrong) :]
            start = idx + len(right)
    return text


# Narrow contextual repairs only. Real shop names, ratios and biological terms
# are common dictation targets, so never rewrite bare 分店、比例、分裂.
_SHEET_REPAIRS = (
    (re.compile(r"空白工作[铺谱步]"), "空白工作簿"),
    (re.compile(r"((?:数据|表格|需要|都要|请|按列)(?:要|需要)?)分裂(?=显示|展示|填入|排列)"), r"\1分列"),
    (re.compile(r"^分裂显示$"), "分列显示"),
    (re.compile(r"([在到])比例(?=添加|填入|填写|输入|插入)"), r"\1B列"),
    (re.compile(r"([在到])抵劣(?=添加|填入|填写|输入|插入)"), r"\1D列"),
    (re.compile(r"强量(?=占比|统计表)"), "销量"),
    (re.compile(r"百分比1写显示"), "百分比显示"),
    (re.compile(r"中签(?=不要有空行)"), "中间"),
    (re.compile(r"创创建"), "创建"),
)
_QUOTED = re.compile(r'「[^」]*」|“[^”]*”|"[^"]*"|『[^』]*』')


def _correct_commands(t: str) -> str:
    t = _CJK_SPACE_RE.sub("", t)
    for low, canon in _ASCII_CANON.items():
        t = re.sub(
            rf"(?<![A-Za-z]){re.escape(low)}(?![A-Za-z])", canon, t, flags=re.IGNORECASE
        )
    t = _fix_confusions(t)
    for pattern, replacement in _SHEET_REPAIRS:
        t = pattern.sub(replacement, t)
    return t


def correct_asr_text(
    text: str,
    *,
    lexicon: Any = None,
    hints: list[str] | None = None,
    learn: bool = True,
) -> str:
    """Apply conservative command-domain corrections to raw ASR output.

    When `lexicon` (an `AsrLexicon`) is supplied, also repairs near-homophone
    personal names (桑总 -> 商总 / 张总), learns spoken clarifications such as
    "桑树的桑", and strips that meta tail before the command reaches the planner.
    """
    if not text:
        return text
    # Preserve quoted dictation byte for byte, including spaces and punctuation.
    t = text.strip()
    parts = []
    pos = 0
    for match in _QUOTED.finditer(t):
        parts.extend((_correct_commands(t[pos:match.start()]), match.group()))
        pos = match.end()
    t = "".join(parts) + _correct_commands(t[pos:])
    if lexicon is not None and not parts:
        from .asr_lexicon import apply_lexicon_correction, learn_clarification

        if learn:
            t = learn_clarification(t, lexicon)
        t = apply_lexicon_correction(t, lexicon, hints=hints)
    # Drop dangling separators commonly hallucinated at utterance edges.
    t = t.strip(" \t\r\n,，。.;；、")
    return t
