import pytest

from legendas.subs.srt import Cue, format_timecode, parse_srt, parse_timecode, srt_to_vtt, write_srt


def test_format_timecode():
    assert format_timecode(3723.4567) == "01:02:03,457"
    assert format_timecode(59.9996) == "00:01:00,000"
    assert format_timecode(0) == "00:00:00,000"
    assert format_timecode(-1.0) == "00:00:00,000"


def test_parse_timecode():
    assert parse_timecode("01:02:03,457") == pytest.approx(3723.457)
    assert parse_timecode("00:00:01.500") == pytest.approx(1.5)


@pytest.mark.parametrize("bad", ["", "1:2", "aa:bb:cc,ddd", "00:00:01"])
def test_parse_timecode_rejects_garbage(bad):
    with pytest.raises(ValueError):
        parse_timecode(bad)


def test_cues_do_not_share_the_default_flags_list():
    assert Cue(1, 0.0, 1.0, ["a"]).flags is not Cue(2, 1.0, 2.0, ["b"]).flags


def test_write_srt_is_exact_crlf_and_renumbers_from_one(tmp_path):
    path = tmp_path / "legenda.srt"
    write_srt([Cue(7, 1.0, 2.5, ["Olá", "mundo"]), Cue(9, 3.0, 4.0, ["Tchau"])], path)
    assert path.read_bytes() == (
        "1\r\n00:00:01,000 --> 00:00:02,500\r\nOlá\r\nmundo\r\n\r\n2\r\n00:00:03,000 --> 00:00:04,000\r\nTchau\r\n\r\n"
    ).encode("utf-8")  # como um .srt de referência: UTF-8 sem BOM e CRLF


def test_roundtrip_two_line_cue(tmp_path):
    path = tmp_path / "legenda.srt"
    write_srt([Cue(1, 61.25, 63.5, ["Eu não sabia", "que ele ia voltar."])], path)
    [cue] = parse_srt(path.read_text(encoding="utf-8"))
    assert (cue.index, cue.start, cue.end, cue.lines) == (1, pytest.approx(61.25), pytest.approx(63.5), ["Eu não sabia", "que ele ia voltar."])


def test_parse_accepts_crlf_and_bom():
    text = "﻿1\r\n00:00:01,000 --> 00:00:02,000\r\nOlá\r\n\r\n2\r\n00:00:03,000 --> 00:00:04,000\r\nTchau\r\n"
    assert [c.lines for c in parse_srt(text)] == [["Olá"], ["Tchau"]]


def test_parse_tolerates_extra_blank_lines_and_positioning():
    text = "\n\n1\n00:00:01,000 --> 00:00:02,000 X1:100 X2:200\nOlá\n\n\n\n2\n00:00:03,000 --> 00:00:04,000\nTchau\n\n\n"
    cues = parse_srt(text)
    assert [(c.index, c.start, c.end) for c in cues] == [(1, 1.0, 2.0), (2, 3.0, 4.0)]


def test_parse_rejects_a_block_without_timecodes():
    with pytest.raises(ValueError, match="tempo"):
        parse_srt("1\nisto não é um tempo\nOlá\n")


def test_empty_text_has_no_cues():
    assert parse_srt("") == [] and parse_srt("\n\n") == []


def test_vtt_header_and_dot_separator():
    vtt = srt_to_vtt("1\n00:00:01,000 --> 00:00:02,500\nOlá\n")
    assert vtt.startswith("WEBVTT\n\n") and "00:00:01.000 --> 00:00:02.500" in vtt


def test_vtt_keeps_lines_and_italic_tags():
    vtt = srt_to_vtt("1\n00:00:01,000 --> 00:00:02,500\n<i>Olá</i>\nmundo\n\n2\n00:01:00,000 --> 00:01:01,000\nTchau\n")
    assert "<i>Olá</i>\nmundo\n" in vtt and "00:01:00.000 --> 00:01:01.000\nTchau" in vtt
