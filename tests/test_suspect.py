from helpers import words

from legendas.suspect import find_suspect
from legendas.transcript import Word


def test_normal_sentence_has_no_flags():
    assert find_suspect(words("eu não sabia que ele ia voltar tão cedo", step=0.4)) == []


def test_single_word_repeated_four_times():
    ws = words("sim sim sim sim", step=0.4)
    flag = find_suspect(ws, part=2)[0]
    assert (flag.kind, flag.part, flag.start, flag.end) == ("repetition", 2, 0.0, ws[-1].end)


def test_three_repeats_are_not_suspect():
    assert find_suspect(words("sim sim sim")) == []


def test_two_word_phrase_repeated():
    flags = find_suspect(words("e depois, e depois, e depois, e depois"), part=2)
    assert [(f.kind, f.part, f.start) for f in flags] == [("repetition", 2, 0.0)]


def test_repetition_ignores_case_and_punctuation():
    assert [f.kind for f in find_suspect(words("Sim, sim! SIM. sim?"))] == ["repetition"]


def test_a_long_run_gives_one_flag_not_many():
    ws = words(" ".join(["sim"] * 10))
    flags = find_suspect(ws)
    assert len(flags) == 1 and flags[0].end == ws[-1].end


def test_repetition_starting_mid_sentence():
    ws = words("então ele disse sim sim sim sim e saiu")
    flag = find_suspect(ws)[0]
    assert (flag.start, flag.end) == (ws[3].start, ws[6].end)


def test_fast_speech_window():
    flags = find_suspect(words(" ".join(f"w{i}" for i in range(40)), step=5 / 40))
    assert [f.kind for f in flags] == ["fast_speech"]


def test_speech_at_the_limit_is_not_flagged():
    assert find_suspect(words(" ".join(f"w{i}" for i in range(35)), step=5 / 35)) == []


def test_long_word():
    flag = find_suspect([Word("ah", 10.0, 16.0)])[0]
    assert (flag.kind, flag.start, flag.end) == ("long_word", 10.0, 16.0)


def test_word_of_exactly_the_limit_is_not_flagged():
    assert find_suspect([Word("ah", 10.0, 15.0)]) == []


def test_flags_come_sorted_and_part_defaults_to_none():
    ws = [Word("ah", 50.0, 58.0)] + words("sim sim sim sim", start=100.0)
    flags = find_suspect(ws)
    assert [f.kind for f in flags] == ["long_word", "repetition"] and all(f.part is None for f in flags)


def test_empty_input():
    assert find_suspect([]) == []


def test_film_sized_input_is_fast():
    import time

    ws = words(" ".join(f"palavra{i % 997}" for i in range(20_000)), step=0.3)
    started = time.monotonic()
    assert find_suspect(ws) == []
    assert time.monotonic() - started < 2.0
