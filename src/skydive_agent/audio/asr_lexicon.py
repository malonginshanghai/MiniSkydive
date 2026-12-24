"""User-adaptive Mandarin lexicon for ASR proper-noun (name) correction.

SenseVoice-Small is fast but its generic decoding prior tends to favour very
common Chinese surnames: a spoken "桑总" can be transcribed as "张总" or "商总".
No generic acoustic model can know a user's contacts, so this module keeps a
small per-user lexicon of names/terms with their pinyin and applies a
confusion-aware pinyin distance to repair near-homophone slips cheaply (pure
local string work, no LLM call, <1 ms).

It also understands spoken clarification tails such as "桑树的桑" or "弓长张"
(common Chinese surname mnemonics): the intended character fixes the preceding
"X总" name, gets remembered in the lexicon for future utterances, and the
meta tail is stripped so it is not sent to the planner as part of the command.
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

try:  # pure-Python, tiny; declared in pyproject dependencies
    from pypinyin import Style, lazy_pinyin
except Exception:  # pragma: no cover - degraded gracefully if missing
    Style = None  # type: ignore[assignment]
    lazy_pinyin = None  # type: ignore[assignment]

_CJK = f"{chr(0x4E00)}-{chr(0x9FFF)}"
_CJK_CLASS = f"[{_CJK}]"
_CJK_ANY_RE = re.compile(_CJK_CLASS)

# Longest titles first so "总经理" wins over "经理".
_TITLES: tuple[str, ...] = (
    "总经理",
    "董事长",
    "经理",
    "老板",
    "老师",
    "主任",
    "部长",
    "局长",
    "校长",
    "医生",
    "律师",
    "师傅",
    "书记",
    "总",
    "姐",
    "哥",
    "工",
    "董",
)
_TITLE_ALT = "|".join(_TITLES)
_NAME_TITLE_RE = re.compile(rf"(?P<name>{_CJK_CLASS})(?P<title>{_TITLE_ALT})")

# Spoken surname mnemonics -> intended character.
_MNEMONICS: dict[str, str] = {
    "弓长张": "张",
    "立早章": "章",
    "木子李": "李",
    "口天吴": "吴",
    "古月胡": "胡",
    "言午许": "许",
    "双木林": "林",
    "耳东陈": "陈",
    "文刀刘": "刘",
    "关耳郑": "郑",
    "三横王": "王",
    "草头黄": "黄",
    "大肚黄": "黄",
    "木易杨": "杨",
    "禾口程": "程",
    "人可何": "何",
    "水工江": "江",
    "文刀刘": "刘",
    "西早覃": "覃",
    "丘山岳": "岳",
    "口天吴": "吴",
    "言午许": "许",
    "双木林": "林",
    "木子李": "李",
}
_MNEMONIC_BY_LEN = sorted(_MNEMONICS.items(), key=lambda kv: -len(kv[0]))

# "桑树的桑" / "桑总的桑" / "商人的商": one CJK char, up to 2 chars, 的, same char.
_CLAR_RE = re.compile(rf"(?P<ch>{_CJK_CLASS}){_CJK_CLASS}{{0,2}}的(?P=ch)$")

# Pinyin initials and the confusions that cheap short-utterance ASR commonly makes.
_INITIALS = (
    "zh", "ch", "sh",
    "b", "p", "m", "f", "d", "t", "n", "l", "g", "k", "h",
    "j", "q", "x", "r", "z", "c", "s", "y", "w",
)
_PAIR_COSTS: dict[tuple[str, str], float] = {}
for _a, _b in (
    ("zh", "z"),
    ("ch", "c"),
    ("sh", "s"),
    ("n", "l"),
):
    _PAIR_COSTS[(_a, _b)] = 0.3
    _PAIR_COSTS[(_b, _a)] = 0.3
# Cross sibilant slips (e.g. 张/商) are weaker evidence than flat/retroflex pairs.
for _a in ("z", "zh", "c", "ch", "s", "sh"):
    for _b in ("z", "zh", "c", "ch", "s", "sh"):
        if _a != _b and (_a, _b) not in _PAIR_COSTS:
            _PAIR_COSTS[(_a, _b)] = 0.9
_FUZZY_FINALS = {"ang": "an", "eng": "en", "ing": "in", "iang": "ian", "uang": "uan"}

DIRECT_FIX_LIMIT = 0.75
HINT_FIX_LIMIT = 1.0
HINT_SUPPORT_LIMIT = 0.45


def default_lexicon_path() -> Path:
    env = os.environ.get("SKYDIVE_ASR_LEXICON", "").strip()
    if env:
        return Path(env).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Skydive-Agent" / "asr_lexicon.json"
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else (Path.home() / "AppData" / "Local")
        return root / "MiniSkydive" / "asr_lexicon.json"
    return Path.home() / ".config" / "skydive-agent" / "asr_lexicon.json"


def _pinyin(text: str) -> tuple[str, ...]:
    if lazy_pinyin is None or not text:
        return ()
    try:
        return tuple(str(s).lower() for s in lazy_pinyin(text, style=Style.NORMAL, errors="ignore"))
    except Exception:
        return ()


def _split_syllable(s: str) -> tuple[str, str]:
    for ini in _INITIALS:
        if s.startswith(ini) and len(s) > len(ini):
            return ini, s[len(ini) :]
    return "", s


def _norm_final(f: str) -> str:
    return _FUZZY_FINALS.get(f, f)


def _syllable_cost(a: str, b: str) -> float:
    if not a or not b or a == b:
        return 0.0
    ia, fa = _split_syllable(a)
    ib, fb = _split_syllable(b)
    same_final = _norm_final(fa) == _norm_final(fb)
    if same_final:
        if ia == ib:
            return 0.15  # only a nasal final difference (ang/an, eng/en, ing/in)
        if (ia, ib) in _PAIR_COSTS:
            return _PAIR_COSTS[(ia, ib)]
        return 2.0
    if ia == ib:
        return 1.5
    return 2.0


def pinyin_cost(observed: str, intended: str) -> float:
    """Confusion-aware pinyin distance between two same-length CJK strings."""
    if not observed or not intended or observed == intended:
        return 0.0
    py_a = _pinyin(observed)
    py_b = _pinyin(intended)
    if not py_a or not py_b:
        return 2.0 * max(len(observed), len(intended))
    if len(py_a) != len(py_b):
        # Compare only the shared suffix (titles at the end matter most) + length penalty.
        n = min(len(py_a), len(py_b))
        base = sum(_syllable_cost(py_a[-n + i], py_b[-n + i]) for i in range(n))
        return base + 1.0 * abs(len(py_a) - len(py_b))
    return sum(_syllable_cost(a, b) for a, b in zip(py_a, py_b))


@dataclass
class LexiconEntry:
    term: str
    source: str = "manual"
    hits: int = 0

    @property
    def title(self) -> str:
        for t in _TITLES:
            if self.term.endswith(t) and len(self.term) > len(t):
                return t
        return ""


class AsrLexicon:
    """Thread-safe JSON-backed proper-noun lexicon."""

    def __init__(self, path: Path | str | None = None, *, max_entries: int = 256):
        self.path = Path(path) if path else default_lexicon_path()
        self.max_entries = max_entries
        self._lock = threading.RLock()
        self._entries: dict[str, LexiconEntry] = {}
        self._load()

    def _load(self) -> None:
        try:
            if not self.path.is_file():
                return
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return
        raw = data.get("entries") if isinstance(data, dict) else None
        if isinstance(raw, dict):  # tolerate {"term": {...}} shape
            raw = [{"term": k, **(v if isinstance(v, dict) else {})} for k, v in raw.items()]
        if not isinstance(raw, list):
            return
        for item in raw:
            if not isinstance(item, dict):
                continue
            term = str(item.get("term") or "").strip()
            if not self._valid_term(term):
                continue
            self._entries[term] = LexiconEntry(
                term=term,
                source=str(item.get("source") or "manual"),
                hits=int(item.get("hits") or 0),
            )

    def _valid_term(self, term: str) -> bool:
        if not term or len(term) < 2 or len(term) > 8:
            return False
        return bool(_CJK_ANY_RE.search(term))

    def save(self) -> None:
        with self._lock:
            payload = {
                "version": 1,
                "entries": [
                    {"term": e.term, "source": e.source, "hits": e.hits}
                    for e in sorted(self._entries.values(), key=lambda e: (-e.hits, e.term))
                ],
            }
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                fd, tmp = tempfile.mkstemp(prefix=".asr_lexicon.", suffix=".tmp", dir=str(self.path.parent))
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as fh:
                        json.dump(payload, fh, ensure_ascii=False, indent=2)
                    os.replace(tmp, self.path)
                finally:
                    if os.path.exists(tmp):
                        os.unlink(tmp)
            except Exception:
                pass

    def add(self, term: str, *, source: str = "manual") -> bool:
        term = (term or "").strip()
        if not self._valid_term(term):
            return False
        with self._lock:
            existing = self._entries.get(term)
            if existing is not None:
                existing.hits += 1
            else:
                if len(self._entries) >= self.max_entries:
                    victim = min(self._entries.values(), key=lambda e: (e.hits, e.term))
                    if victim.hits > 2:  # never evict frequently used names for one-offs
                        return False
                    self._entries.pop(victim.term, None)
                self._entries[term] = LexiconEntry(term=term, source=source, hits=1)
        self.save()
        return True

    def remove(self, term: str) -> bool:
        with self._lock:
            ok = self._entries.pop(term.strip(), None) is not None
        if ok:
            self.save()
        return ok

    def terms(self) -> list[str]:
        with self._lock:
            return [e.term for e in sorted(self._entries.values(), key=lambda e: (-e.hits, e.term))]

    def entries(self) -> list[LexiconEntry]:
        with self._lock:
            return list(self._entries.values())

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)


def learn_clarification(text: str, lexicon: AsrLexicon) -> str:
    """Fix a name from a trailing spoken clarification, learn it, and strip the meta tail.

    Example: "发消息给商总，桑树的桑" -> "发消息给桑总" and lexicon learns "桑总".
    Returns the input unchanged when no clarification is present.
    """
    if not text:
        return text
    stripped = text.strip()
    body = stripped.rstrip(" \t\r\n,，。.;；、")
    intended = ""
    cut = -1

    m = _CLAR_RE.search(body)
    if m:
        intended = m.group("ch")
        cut = m.start()
    else:
        compact = body.replace(" ", "")
        for phrase, ch in _MNEMONIC_BY_LEN:
            if compact.endswith(phrase):
                intended = ch
                # map compact cut back onto the original string (phrases are CJK-only)
                cut = max(0, len(body) - len(phrase))
                break
    if not intended or cut <= 0:
        return text

    head = body[:cut]
    # Drop connectors left over from contrasts such as "不是商人的商，是桑树的桑".
    head = head.rstrip(" \t\r\n,，。.;；、是")
    meta = re.search(rf"(?:不是|而不是)[^。！？,!?]{{0,16}}$", head)
    if meta and any(ch in meta.group(0) for ch in ("的", "，", ",", "是")):
        head = head[: meta.start()].rstrip(" \t\r\n,，。.;；、")

    matches = list(_NAME_TITLE_RE.finditer(head))
    if not matches:
        # Not a name clarification (e.g. ordinary phrase); leave untouched.
        return text

    # Choose the name slot whose current character is phonetically nearest the intended one,
    # preferring the rightmost on ties.
    best = min(
        matches,
        key=lambda mm: (pinyin_cost(mm.group("name"), intended), -mm.start()),
    )
    name_char = best.group("name")
    title = best.group("title")
    if name_char != intended:
        head = head[: best.start("name")] + intended + head[best.end("name") :]
    learned = intended + title
    if lexicon is not None:
        lexicon.add(learned, source="clarification")
    return head


def _best_replacement(
    observed: str,
    entries: list[LexiconEntry],
    hints: list[str],
    hint_cache: dict[tuple[str, str], float],
) -> str:
    """Pick a lexicon entry that better explains `observed` than the literal transcript."""
    candidates: list[tuple[float, float, LexiconEntry]] = []
    obs_len = len(observed)
    for e in entries:
        title = e.title
        if not title:
            continue
        # The observed span must already end with the same title and have the same length.
        if obs_len != len(e.term) or not observed.endswith(title):
            continue
        cost_final = pinyin_cost(observed, e.term)
        cost_hint = 99.0
        for h in hints:
            key = (h, e.term)
            val = hint_cache.get(key)
            if val is None:
                best = 99.0
                title_esc = re.escape(title)
                for hm in re.finditer(rf"{_CJK_CLASS}{title_esc}", h):
                    start = hm.start() - (len(e.term) - 1 - len(title))
                    end = start + len(e.term)
                    if start < 0 or end > len(h):
                        continue
                    span = h[start:end]
                    if span.endswith(title) and all("\u4e00" <= c <= "\u9fff" for c in span):
                        best = min(best, pinyin_cost(span, e.term))
                val = best
                hint_cache[key] = val
            if val < cost_hint:
                cost_hint = val
        threshold = DIRECT_FIX_LIMIT + 0.25 * max(0, len(e.term) - 2)
        hint_limit = HINT_FIX_LIMIT + 0.25 * max(0, len(e.term) - 2)
        if cost_final > threshold and not (cost_hint <= HINT_SUPPORT_LIMIT and cost_final <= hint_limit):
            continue
        candidates.append((cost_final, cost_hint, e))
    if not candidates:
        return observed

    # Strong partial-speech evidence wins over a generic (possibly biased) final decode.
    hint_exact = [c for c in candidates if c[1] <= HINT_SUPPORT_LIMIT]
    pool = hint_exact if hint_exact else candidates
    pool.sort(key=lambda c: (c[0], c[1]))
    best_final, best_hint, best_entry = pool[0]

    # Refuse to guess when two different names fit the final transcript equally well and
    # there is no partial-speech tie-breaker.
    if not hint_exact and len(pool) > 1:
        second = pool[1]
        if abs(second[0] - best_final) < 1e-6 and second[1] >= best_hint:
            return observed
    if best_entry.term == observed:
        return observed
    if best_final > DIRECT_FIX_LIMIT and not (best_hint <= HINT_SUPPORT_LIMIT and best_final <= HINT_FIX_LIMIT + 0.25 * max(0, len(best_entry.term) - 2)):
        return observed
    return best_entry.term


def apply_lexicon_correction(
    text: str,
    lexicon: AsrLexicon | None,
    *,
    hints: list[str] | None = None,
) -> str:
    """Repair near-homophone personal names using the user lexicon (+ optional partial ASR hints)."""
    if not text or lexicon is None or len(lexicon) == 0:
        return text
    entries = lexicon.entries()
    hint_list = [h for h in (hints or []) if h]
    hint_cache: dict[tuple[str, str], float] = {}
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if not ("\u4e00" <= ch <= "\u9fff"):
            out.append(ch)
            i += 1
            continue
        # At each CJK position, collect the longest lexicon title that starts here.
        matched_title = ""
        for t in _TITLES:
            if text.startswith(t, i) and len(t) > len(matched_title):
                matched_title = t
        if matched_title:
            replaced = None
            # Try candidate spans of lengths present in the lexicon ending with this title.
            lengths = sorted({len(e.term) for e in entries if e.title == matched_title}, reverse=True)
            for L in lengths:
                end = i + len(matched_title)
                start = end - L
                if start < 0 or end > n:
                    continue
                span = text[start:end]
                if len(span) != L or not all("\u4e00" <= c <= "\u9fff" for c in span):
                    continue
                new_span = _best_replacement(span, entries, hint_list, hint_cache)
                if new_span != span:
                    replaced = (start, new_span, end)
                    break
            if replaced:
                start, new_span, end = replaced
                # Replacements preserve length, so `out` currently holds exactly text[:i].
                del out[start:]
                out.append(new_span)
                i = end
                continue
            out.append(ch)
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def reconsider_asr_text(
    final_text: str,
    partial_texts: list[str] | None,
    lexicon: AsrLexicon | None = None,
) -> str:
    """Apply lexicon + partial-utterance voting to a final ASR transcript."""
    if not final_text:
        return final_text
    lex = lexicon if lexicon is not None else get_default_lexicon()
    fixed = learn_clarification(final_text, lex)
    return apply_lexicon_correction(fixed, lex, hints=partial_texts)


_LEXICON_LOCK = threading.Lock()
_LEXICONS: dict[str, AsrLexicon] = {}


def get_lexicon(path: str = "") -> AsrLexicon:
    """Process-wide shared lexicon (so web session & ASR thread see each other's learns)."""
    resolved = Path(path).expanduser() if path else default_lexicon_path()
    key = str(resolved)
    with _LEXICON_LOCK:
        lex = _LEXICONS.get(key)
        if lex is None:
            lex = AsrLexicon(resolved)
            _LEXICONS[key] = lex
        return lex


def get_default_lexicon() -> AsrLexicon:
    return get_lexicon("")
