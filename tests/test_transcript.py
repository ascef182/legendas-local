import json

import pytest

from legendas.transcript import (
    Flag,
    PartResult,
    Transcript,
    Word,
    load_transcript,
    merge_parts,
    offset_words,
    sanitize_words,
    save_transcript,
)


def test_roundtrip(tmp_path):
    original = Transcript(
        language="pt",
        variant="pt-PT",
        duration_s=5661.9,
        words=[Word("Olá,", 0.1, 0.4, 0.93), Word("mundo.", 0.5, 0.9, None)],
        flags=[Flag("repetition", 10.0, 12.5, 2, "sim sim sim sim")],
    )
    path = tmp_path / "transcricao.json"
    save_transcript(original, path)
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 1
    assert load_transcript(path) == original


def test_load_rejects_unknown_version(tmp_path):
    path = tmp_path / "transcricao.json"
    path.write_text(json.dumps({"version": 2}), encoding="utf-8")
    with pytest.raises(ValueError, match="versão"):
        load_transcript(path)


def test_sanitize_fixes_inverted_zero_and_overlap():
    out = sanitize_words([Word("a", 1.0, 0.5), Word("b", 1.2, 1.2), Word(" ", 2.0, 2.1), Word("c", 1.21, 1.4)])
    assert [w.text for w in out] == ["a", "b", "c"]
    assert all(w.end > w.start for w in out)
    assert all(x.end <= y.start for x, y in zip(out, out[1:]))


def test_sanitize_leaves_valid_words_untouched():
    valid = [Word("um", 0.0, 0.3, 0.9), Word("dois", 0.4, 0.8, 0.8), Word("três", 1.0, 1.5, None)]
    assert sanitize_words(valid) == valid


def test_sanitize_strips_text_and_drops_empty():
    out = sanitize_words([Word("  oi ", 0.0, 0.2), Word("", 0.3, 0.4), Word("\n", 0.5, 0.6)])
    assert [w.text for w in out] == ["oi"]


def test_sanitize_clamps_negative_start():
    out = sanitize_words([Word("a", -0.5, 0.2)])
    assert out[0].start == 0.0 and out[0].end == 0.2


def test_sanitize_handles_words_with_the_same_start():
    out = sanitize_words([Word("a", 5.0, 5.5), Word("b", 5.0, 5.6), Word("c", 5.0, 5.0)])
    assert all(w.end > w.start for w in out)
    assert all(x.start < y.start and x.end <= y.start for x, y in zip(out, out[1:]))


def test_sanitize_overlapping_word_ends_the_previous_one_where_it_starts():
    out = sanitize_words([Word("a", 1.0, 2.0), Word("b", 1.5, 2.5)])
    assert (out[0].start, out[0].end, out[1].start) == (1.0, 1.5, 1.5)


def test_offset_words_shifts_without_touching_the_input():
    words = [Word("a", 0.5, 1.0, 0.7)]
    shifted = offset_words(words, 300.0)
    assert shifted == [Word("a", 300.5, 301.0, 0.7)]
    assert words[0].start == 0.5


def test_merge_parts_orders_by_index_not_input_order():
    part1 = PartResult(1, 0.0, 300.0, [Word("a", 1.0, 1.2)], [Flag("long_word", 1.0, 7.0, 1, "x")])
    part2 = PartResult(2, 300.0, 600.0, [Word("b", 301.0, 301.2)], [Flag("repetition", 310.0, 315.0, 2, "y")])
    words, flags = merge_parts([part2, part1])
    assert [w.text for w in words] == ["a", "b"]
    assert [f.part for f in flags] == [1, 2]
