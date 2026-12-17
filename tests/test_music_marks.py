from helpers import words

from legendas.chunks import Chunk
from legendas.music import MusicSpan
from legendas.subs.music_marks import build_marked_cues
from legendas.subs.profiles import get_profile
from legendas.subs.timing import check_hard_rules

PT = get_profile("pt-PT")


def lines_of(cues):
    return [c.lines for c in cues]


def test_sung_cue_gets_note_symbols_and_still_fits():
    cues = build_marked_cues(words("quando o sol nasce", start=10.0), [Chunk(1, 9.0, 20.0)], [], PT, "pt")
    assert lines_of(cues) == [["♪ quando o sol nasce ♪"]]


def test_dialogue_over_music_is_not_marked():
    cues = build_marked_cues(words("boa noite a todos", start=10.0), [Chunk(1, 100.0, 120.0)], [], PT, "pt")
    assert lines_of(cues) == [["boa noite a todos"]]


def test_a_cue_never_mixes_sung_and_spoken_words():
    ws = words("boa noite", start=1.0) + words("la la la", start=5.0)
    cues = build_marked_cues(ws, [Chunk(1, 4.0, 10.0)], [], PT, "pt")
    assert lines_of(cues) == [["boa noite"], ["♪ la la la ♪"]]


def test_long_sung_text_keeps_forty_two_characters_per_line():
    ws = words(" ".join(["palavra"] * 14), step=0.5, start=10.0)
    cues = build_marked_cues(ws, [Chunk(1, 9.0, 30.0)], [], PT, "pt")
    assert len(cues) >= 2
    for cue in cues:
        assert all(len(line) <= 42 for line in cue.lines) and len(cue.lines) <= 2
        assert cue.lines[0].startswith("♪ ") and cue.lines[-1].endswith(" ♪")
    assert check_hard_rules(cues, PT) == []


def test_a_nearly_full_single_line_is_rebroken_to_make_room_for_the_notes():
    text = "a" * 19 + " " + "b" * 19  # 39 caracteres: cabe numa linha sozinho, mas com os ♪ passa de 42
    cues = build_marked_cues(words(text, start=10.0), [Chunk(1, 9.0, 20.0)], [], PT, "pt")
    assert lines_of(cues) == [["♪ " + "a" * 19, "b" * 19 + " ♪"]]


def test_instrumental_piece_becomes_a_lone_note_block_in_time_order():
    ws = words("antes", start=1.0) + words("depois", start=60.0)
    cues = build_marked_cues(ws, [], [MusicSpan(20.0, 26.0, "instrumental")], PT, "pt")
    assert lines_of(cues) == [["antes"], ["♪"], ["depois"]]
    assert [c.index for c in cues] == [1, 2, 3]
    assert (cues[1].start, cues[1].end) == (20.0, 26.0) and cues[1].flags == []


def test_a_long_instrumental_piece_is_clamped_to_the_maximum_duration():
    cues = build_marked_cues([], [], [MusicSpan(20.0, 60.0, "instrumental")], PT, "pt")
    assert lines_of(cues) == [["♪"]] and cues[0].end == 27.0 and cues[0].flags == ["duration_clamped"]
    assert check_hard_rules(cues, PT) == []


def test_no_music_means_the_plain_cues():
    ws = words("um dois três quatro", start=1.0)
    plain = build_marked_cues(ws, [], [], PT, "pt")
    assert lines_of(plain) == [["um dois três quatro"]]
