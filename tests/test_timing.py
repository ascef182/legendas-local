import pytest

from legendas.subs.profiles import get_profile
from legendas.subs.srt import Cue
from legendas.subs.timing import Violation, check_hard_rules, fix_timing

PT = get_profile("pt-PT")
GAP = 2 / 24


def test_short_cue_extended_to_min_duration():
    out = fix_timing([Cue(1, 1.0, 1.2, ["Oi"]), Cue(2, 5.0, 6.0, ["Tchau"])], PT, 24.0)
    assert out[0].end == pytest.approx(1.0 + 5 / 6)
    assert "short" not in out[0].flags


def test_extension_stops_before_next_cue_minus_gap_and_flags_short():
    out = fix_timing([Cue(1, 1.0, 1.2, ["Oi"]), Cue(2, 1.3, 2.5, ["Tchau"])], PT, 24.0)
    assert out[0].end == pytest.approx(1.3 - GAP)
    assert "short" in out[0].flags


def test_cps_flagged_only_above_the_limit():
    out = fix_timing([Cue(1, 0.0, 2.0, ["x" * 30, "y" * 30]), Cue(2, 5.0, 7.0, ["z" * 34])], PT, 24.0)
    assert "cps" in out[0].flags  # 60 caracteres em 2,0 s = 30 cps
    assert "cps" not in out[1].flags  # 34 em 2,0 s = 17 cps, no limite


def test_minimum_gap_is_enforced_by_shortening_the_previous_cue():
    out = fix_timing([Cue(1, 1.0, 3.0, ["a"]), Cue(2, 3.0, 5.0, ["b"])], PT, 24.0)
    assert out[0].end == pytest.approx(3.0 - GAP) and out[1].start == 3.0


def test_deep_overlap_pushes_the_later_cue_forward():
    out = fix_timing([Cue(1, 1.0, 3.0, ["a"]), Cue(2, 1.1, 2.0, ["b"])], PT, 24.0)
    assert out[0].end == 3.0 and out[1].start == pytest.approx(3.0 + GAP) and out[1].end > out[1].start


def test_no_overlap_after_fix_with_inverted_and_unsorted_input_times():  # Review Focus 4
    messy = [Cue(1, 5.0, 4.0, ["a"]), Cue(2, 4.5, 6.0, ["b"]), Cue(3, 3.0, 3.5, ["c"]), Cue(4, 4.4, 4.4, ["d"])]
    out = fix_timing(messy, PT, 24.0)
    assert check_hard_rules(out, PT) == []
    assert [c.start for c in out] == sorted(c.start for c in out)
    assert all(b.start - a.end >= GAP - 1e-9 for a, b in zip(out, out[1:]))
    assert [c.index for c in out] == [1, 2, 3, 4]


def test_does_not_mutate_the_input_and_renumbers():
    original = [Cue(7, 1.0, 1.2, ["Oi"]), Cue(9, 5.0, 6.0, ["Tchau"])]
    out = fix_timing(original, PT, 24.0)
    assert [c.end for c in original] == [1.2, 6.0] and original[0].flags == []
    assert [c.index for c in out] == [1, 2]


def test_extension_never_exceeds_the_maximum_duration():
    out = fix_timing([Cue(1, 0.0, 6.9, ["a"])], PT, 24.0)
    assert out[0].end - out[0].start <= PT.max_duration


def test_fix_timing_of_nothing():
    assert fix_timing([], PT, 24.0) == []


def test_hard_rules_detect_three_lines_and_long_line_and_overlap():
    cues = [
        Cue(1, 0.0, 2.0, ["a", "b", "c"]),
        Cue(2, 3.0, 5.0, ["x" * 43]),
        Cue(3, 4.5, 6.0, ["ok"]),
    ]
    assert check_hard_rules(cues, PT) == [
        Violation(1, "lines", "3 linhas (máximo 2)"),
        Violation(2, "chars", "linha com 43 caracteres (máximo 42)"),
        Violation(3, "overlap", "começa antes de a legenda anterior terminar"),
    ]


def test_hard_rules_ignore_the_chars_of_too_long_cues_but_not_other_rules():
    cue = Cue(1, 0.0, 9.0, ["x" * 60], flags=["too_long"])
    assert [v.rule for v in check_hard_rules([cue], PT)] == ["duration"]


def test_hard_rules_detect_inverted_times_and_out_of_order_cues():
    cues = [Cue(1, 5.0, 4.0, ["a"]), Cue(2, 1.0, 2.0, ["b"])]
    rules = [v.rule for v in check_hard_rules(cues, PT)]
    assert "order" in rules


def test_clean_cues_have_no_violations():
    assert check_hard_rules([Cue(1, 0.0, 2.0, ["Olá"]), Cue(2, 3.0, 4.0, ["mundo"])], PT) == []
