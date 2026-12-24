"""Tests for user-adaptive Mandarin name lexicon (pinyin fuzzy repair + clarification learning)."""
from __future__ import annotations

from pathlib import Path

from skydive_agent.audio.asr_correction import correct_asr_text
from skydive_agent.audio.asr_lexicon import (
    AsrLexicon,
    apply_lexicon_correction,
    learn_clarification,
    reconsider_asr_text,
)


def _lex(tmp_path: Path, *terms: str) -> AsrLexicon:
    lex = AsrLexicon(tmp_path / "asr_lexicon.json")
    for t in terms:
        lex.add(t)
    return lex


def test_learns_and_strips_spoken_clarification(tmp_path: Path) -> None:
    lex = _lex(tmp_path)
    out = correct_asr_text("发消息给商总，桑树的桑", lexicon=lex)
    assert out == "发消息给桑总"
    assert lex.terms() == ["桑总"]
    # Persisted across reloads so future utterances benefit automatically.
    assert AsrLexicon(tmp_path / "asr_lexicon.json").terms() == ["桑总"]


def test_learns_from_concatenated_clarification_without_comma(tmp_path: Path) -> None:
    lex = _lex(tmp_path)
    assert learn_clarification("发消息给商总桑树的桑", lex) == "发消息给桑总"
    assert learn_clarification("给商总发消息，不是商人的商，是桑树的桑", lex) == "给桑总发消息"
    assert "桑总" in lex.terms()


def test_mnemonic_clarification(tmp_path: Path) -> None:
    lex = _lex(tmp_path)
    assert learn_clarification("发消息给商总，弓长张", lex) == "发消息给张总"
    assert "张总" in lex.terms()


def test_pinyin_fuzzy_repairs_near_homophone_names(tmp_path: Path) -> None:
    lex = _lex(tmp_path, "桑总", "张总")
    # flat/retroflex s/sh slip -> fixed
    assert correct_asr_text("发消息给商总", lexicon=lex) == "发消息给桑总"
    assert correct_asr_text("发消息给尚总", lexicon=lex) == "发消息给桑总"
    # exact name is kept
    assert correct_asr_text("发消息给张总", lexicon=lex) == "发消息给张总"


def test_partial_speech_hypotheses_override_biased_final(tmp_path: Path) -> None:
    lex = _lex(tmp_path, "桑总", "张总")
    # Real failure mode: partials hear 商总/桑总, final decode snaps to common surname 张总.
    assert reconsider_asr_text("发消息给张总", ["发消息给商总"], lex) == "发消息给桑总"
    assert reconsider_asr_text("发消息给张总", ["发消息给桑总"], lex) == "发消息给桑总"
    # Without any partial support, do not second-guess an exact lexicon match.
    assert reconsider_asr_text("发消息给张总", [], lex) == "发消息给张总"


def test_no_false_positives_for_unrelated_surnames_or_words(tmp_path: Path) -> None:
    lex = _lex(tmp_path, "黄总")
    assert apply_lexicon_correction("发消息给王总", lex) == "发消息给王总"
    assert apply_lexicon_correction("发消息给张总", lex) == "发消息给张总"
    assert apply_lexicon_correction("打开总结", lex) == "打开总结"
    assert apply_lexicon_correction("打开总经理办公室", lex) == "打开总经理办公室"
    # A clarification-like tail without a name/title context is left untouched.
    assert learn_clarification("打开微信的微", lex) == "打开微信的微"


def test_lexicon_persists_hits_and_removal(tmp_path: Path) -> None:
    lex = _lex(tmp_path, "桑总", "张总")
    assert set(lex.terms()) == {"桑总", "张总"}
    assert lex.remove("张总") is True
    reloaded = AsrLexicon(tmp_path / "asr_lexicon.json")
    assert reloaded.terms() == ["桑总"]


def test_lexicon_cli_add_and_list(tmp_path: Path, monkeypatch, capsys) -> None:
    from skydive_agent import cli

    monkeypatch.setenv("SKYDIVE_ASR_LEXICON", str(tmp_path / "cli_lex.json"))
    cli.main(["lexicon", "add", "桑总", "张总"])
    out = capsys.readouterr().out
    assert "added: 桑总" in out and "张总" in out
    cli.main(["lexicon", "list"])
    assert "桑总" in capsys.readouterr().out


def test_system_prompt_has_spoken_name_grounding_hint() -> None:
    from skydive_agent.agent.prompts import build_system_prompt

    prompt = build_system_prompt("macos")
    assert "Spoken names & homophones" in prompt
