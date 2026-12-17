from legendas.subs.srt import Cue
from legendas.subs.txt import parse_txt, write_txt


def test_write_txt_is_exact_crlf_without_numbers_or_times(tmp_path):
    path = tmp_path / "legenda.txt"
    write_txt([Cue(1, 1.0, 2.0, ["Olá", "mundo"]), Cue(2, 3.0, 4.0, ["Tchau"])], path)
    raw = path.read_bytes()
    assert raw == "Olá\r\nmundo\r\n\r\nTchau\r\n\r\n".encode("utf-8")
    assert not raw.startswith(b"\xef\xbb\xbf")  # sem BOM


def test_parse_txt_roundtrip(tmp_path):
    path = tmp_path / "legenda.txt"
    write_txt([Cue(1, 1.0, 2.0, ["Olá", "mundo"]), Cue(2, 3.0, 4.0, ["Tchau"])], path)
    assert parse_txt(path.read_text(encoding="utf-8")) == [["Olá", "mundo"], ["Tchau"]]


def test_parse_txt_accepts_lf_cr_and_bom():
    expected = [["Olá", "mundo"], ["Tchau"]]
    assert parse_txt("﻿Olá\nmundo\n\nTchau\n") == expected
    assert parse_txt("Olá\rmundo\r\rTchau\r") == expected
    assert parse_txt("Olá\r\nmundo\r\n\r\nTchau") == expected


def test_parse_txt_ignores_extra_blank_lines_and_trailing_spaces():
    assert parse_txt("\n\nOlá  \nmundo\t\n\n\n\n  \nTchau   \n\n\n") == [["Olá", "mundo"], ["Tchau"]]


def test_parse_txt_of_nothing():
    assert parse_txt("") == [] and parse_txt("\n \n\n") == []


def test_empty_cue_list_writes_an_empty_file(tmp_path):
    path = tmp_path / "legenda.txt"
    write_txt([], path)
    assert path.read_bytes() == b"" and parse_txt(path.read_text(encoding="utf-8")) == []
