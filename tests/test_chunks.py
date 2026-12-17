from pathlib import Path

import pytest

from legendas.chunks import Chunk, Silence, build_silencedetect_command, parse_silencedetect, plan_chunks


def spans(chunks):
    return [(c.start, c.end) for c in chunks]


def test_no_silence_hard_cuts():
    assert spans(plan_chunks(1000.0, [])) == [(0, 300), (300, 600), (600, 900), (900, 1000)]


def test_cuts_at_midpoint_closest_to_target():
    silences = [Silence(249, 251), Silence(309, 311)]  # pontos médios 250 e 310
    assert plan_chunks(700.0, silences)[0].end == 310.0


def test_ignores_silences_outside_window():
    assert plan_chunks(700.0, [Silence(99, 101), Silence(399, 401)])[0].end == 300.0


def test_short_audio_is_one_chunk():
    assert spans(plan_chunks(120.0, [])) == [(0, 120)]


def test_tail_under_30s_merges():
    chunks = plan_chunks(620.0, [])
    assert len(chunks) == 2 and chunks[-1].end == 620.0


def test_chunk_indexes_start_at_one():
    assert [c.index for c in plan_chunks(1000.0, [])] == [1, 2, 3, 4]


def test_non_positive_duration_has_no_chunks():
    assert plan_chunks(0.0, []) == [] and plan_chunks(-5.0, []) == []


@pytest.mark.parametrize("dur", [61.0, 300.0, 999.9, 5963.4])
def test_chunks_cover_audio_without_gap_or_overlap(dur):
    chunks = plan_chunks(dur, [Silence(s, s + 1.0) for s in range(200, int(dur), 47)])
    assert chunks[0].start == 0.0 and chunks[-1].end == dur
    assert all(a.end == b.start for a, b in zip(chunks, chunks[1:]))
    assert all(c.end > c.start for c in chunks)


def test_every_chunk_but_the_last_is_within_the_window():
    chunks = plan_chunks(3000.0, [Silence(s, s + 1.0) for s in range(10, 3000, 47)])
    assert all(180.0 <= c.end - c.start <= 360.0 for c in chunks[:-1])


SILENCEDETECT_TEXT = """\
Input #0, wav, from 'audio.wav':
[silencedetect @ 0x600003d34000] silence_start: 12.5
[silencedetect @ 0x600003d34000] silence_end: 14 | silence_duration: 1.5
[silencedetect @ 0x600003d34000] silence_start: 100.25
[silencedetect @ 0x600003d34000] silence_end: 101.75 | silence_duration: 1.5
[silencedetect @ 0x600003d34000] silence_start: 590
size=N/A time=00:10:00.00 bitrate=N/A speed= 300x
"""


def test_parse_silencedetect_text_closes_an_open_silence_at_the_end():
    assert parse_silencedetect(SILENCEDETECT_TEXT, 600.0) == [
        Silence(12.5, 14.0),
        Silence(100.25, 101.75),
        Silence(590.0, 600.0),
    ]


def test_parse_silencedetect_clamps_negative_start_and_handles_end_without_start():
    text = "silence_start: -0.0013\nsilence_end: 2.0 | silence_duration: 2.0\nsilence_end: 9.0 | silence_duration: 1\n"
    assert parse_silencedetect(text, 60.0) == [Silence(0.0, 2.0), Silence(0.0, 9.0)]


def test_parse_silencedetect_with_no_silences():
    assert parse_silencedetect("nada de silêncio aqui", 60.0) == []


def test_build_silencedetect_command_exact():
    assert build_silencedetect_command(Path("/j/audio.wav")) == [
        "ffmpeg", "-hide_banner", "-nostdin", "-i", "/j/audio.wav",
        "-af", "silencedetect=noise=-35dB:d=0.5", "-f", "null", "-",
    ]


def test_chunk_is_a_plain_value():
    assert Chunk(1, 0.0, 300.0) == Chunk(index=1, start=0.0, end=300.0)
