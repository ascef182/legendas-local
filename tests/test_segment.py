import random
import time
from pathlib import Path

from helpers import timed_words, words

from legendas.subs.linebreak import break_lines, lines_needed
from legendas.subs.profiles import get_profile
from legendas.subs.segment import build_cues
from legendas.transcript import Word

PT = get_profile("pt-PT")
SAMPLE = (Path(__file__).parent / "fixtures" / "sample_pt.txt").read_text(encoding="utf-8")


def text_of(cue):
    return " ".join(cue.lines)


def hard_ok(cue, profile=PT):
    return (
        cue.end - cue.start <= profile.max_duration
        and len(cue.lines) <= profile.max_lines
        and all(len(line) <= profile.max_chars_per_line for line in cue.lines)
    )


def test_splits_at_sentence_end():
    cues = build_cues(words("Eu fiquei. Ele saiu."), PT, "pt")
    assert [text_of(c) for c in cues] == ["Eu fiquei.", "Ele saiu."]


def test_splits_on_long_pause_without_punctuation():
    ws = words("Eu fiquei", start=0.0) + words("ele saiu", start=3.0)  # pausa de mais de 1,5 s no meio
    assert [text_of(c) for c in build_cues(ws, PT, "pt")] == ["Eu fiquei", "ele saiu"]


def test_long_sentence_splits_at_the_comma():
    text = "Quando cheguei em casa ontem à noite depois de um dia muito longo de trabalho, percebi que tinha esquecido as chaves dentro do carro estacionado na rua."
    cues = build_cues(words(text), PT, "pt")
    assert len(cues) == 2 and cues[0].lines[-1].endswith("trabalho,")
    assert all(hard_ok(c) for c in cues)


def test_short_sentences_that_fit_stay_together_when_there_is_no_pause_or_reason_to_split():
    cues = build_cues(words("Vem cá, senta aqui", step=0.25), PT, "pt")
    assert [text_of(c) for c in cues] == ["Vem cá, senta aqui"]


def test_preserves_all_words_in_order():
    ws = timed_words(SAMPLE)
    cues = build_cues(ws, PT, "pt")
    assert " ".join(text_of(c) for c in cues).split() == [w.text for w in ws]


def test_cue_times_come_from_first_and_last_word_and_indexes_start_at_one():
    ws = words("Eu fiquei. Ele saiu.")
    cues = build_cues(ws, PT, "pt")
    assert [c.index for c in cues] == [1, 2]
    assert (cues[0].start, cues[0].end) == (ws[0].start, ws[1].end)
    assert (cues[1].start, cues[1].end) == (ws[2].start, ws[3].end)


def test_monologue_without_punctuation_respects_hard_limits():  # Review Focus 5
    cues = build_cues(words(" ".join(["palavra"] * 75), step=0.4), PT, "pt")  # 30 s sem pontuação nem pausa
    assert len(cues) >= 2 and all(hard_ok(c) for c in cues)


def test_overlong_token_is_flagged_not_crash():
    cues = build_cues([Word("a" * 60, 0.0, 1.0)], get_profile("en"), "en")
    assert "too_long" in cues[0].flags and cues[0].lines == ["a" * 60]


def test_overlong_token_in_the_middle_does_not_swallow_its_neighbours():
    ws = words("antes " + "x" * 60 + " depois")
    cues = build_cues(ws, PT, "pt")
    assert " ".join(text_of(c) for c in cues).split() == ["antes", "x" * 60, "depois"]
    assert [c for c in cues if "too_long" in c.flags] and all("too_long" not in c.flags for c in cues if "x" * 60 not in text_of(c))


def test_a_word_longer_than_the_maximum_duration_is_clamped():
    cues = build_cues([Word("ah", 10.0, 20.0)], PT, "pt")
    assert (cues[0].start, cues[0].end) == (10.0, 17.0) and "duration_clamped" in cues[0].flags


def test_empty_input():
    assert build_cues([], get_profile("en"), "en") == []


def test_performance_on_film_sized_input():
    rng = random.Random(7)
    vocab = ["casa", "de", "que", "não", "sabia", "ele", "voltar", "cedo,", "mas", "foi.", "eu", "o", "a", "tão"]
    ws = timed_words(" ".join(rng.choice(vocab) for _ in range(20_000)))
    started = time.monotonic()
    cues = build_cues(ws, PT, "pt")
    assert time.monotonic() - started < 10.0 and all(hard_ok(c) for c in cues)


def test_sample_paragraph_has_no_hard_violations():
    cues = build_cues(timed_words(SAMPLE), PT, "pt")
    assert len(cues) > 20 and all(hard_ok(c) for c in cues)


def test_no_cue_ends_with_a_no_end_word_when_a_better_cut_exists():
    cues = build_cues(timed_words(SAMPLE), PT, "pt")
    bad = [c for c in cues[:-1] if c.lines[-1].split()[-1].lower() in {"o", "a", "de", "do", "da", "em", "que", "e", "um", "uma"}]
    assert len(bad) <= len(cues) * 0.05  # no máximo uns poucos casos em que não havia saída melhor


def test_lines_needed_agrees_with_break_lines():
    rng = random.Random(3)
    for _ in range(300):
        ws = ["x" * rng.randint(1, 30) for _ in range(rng.randint(1, 14))]
        expected = break_lines(" ".join(ws), 42, "pt")
        got = lines_needed(ws, 42)
        assert (got is None) == (expected is None)
        if expected is not None:
            assert got == len(expected)
