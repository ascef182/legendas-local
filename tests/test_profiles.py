import dataclasses

import pytest

from legendas.jobs import VARIANTS
from legendas.subs.profiles import PROFILES, StyleProfile, get_profile


def test_profile_values():
    p = get_profile("pt-PT")
    assert (p.max_lines, p.max_chars_per_line, p.max_cps, p.max_duration) == (2, 42, 17.0, 7.0)
    assert p.min_duration == pytest.approx(0.8333, abs=1e-3) and p.min_gap(24.0) == pytest.approx(0.0833, abs=1e-3)
    assert p.pause_split_s == 0.8
    assert get_profile("pt-BR").max_cps == 17.0
    assert get_profile("en").max_cps == 20.0


def test_min_gap_is_two_frames_at_any_frame_rate():
    assert StyleProfile().min_gap(25.0) == pytest.approx(0.08)
    assert StyleProfile().min_gap(30.0) == pytest.approx(2 / 30)


def test_unknown_variant():
    with pytest.raises(KeyError):
        get_profile("es")


def test_every_job_variant_has_a_profile():
    assert set(PROFILES) == set(VARIANTS)


def test_profiles_are_immutable():
    with pytest.raises(dataclasses.FrozenInstanceError):
        get_profile("pt-PT").max_cps = 99.0
