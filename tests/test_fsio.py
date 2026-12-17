import os

import pytest

from legendas.fsio import read_json, sha256_file, write_json_atomic


def test_write_json_atomic_keeps_old_file_on_failure(tmp_path, monkeypatch):
    p = tmp_path / "a.json"
    write_json_atomic(p, {"v": 1})
    monkeypatch.setattr(os, "replace", lambda *a: (_ for _ in ()).throw(OSError("x")))
    with pytest.raises(OSError):
        write_json_atomic(p, {"v": 2})
    assert read_json(p) == {"v": 1}
    assert [f.name for f in tmp_path.iterdir()] == ["a.json"]


def test_json_roundtrip_keeps_accents_readable(tmp_path):
    p = tmp_path / "a.json"
    write_json_atomic(p, {"nome": "ação"})
    assert read_json(p) == {"nome": "ação"}
    assert "ação" in p.read_text(encoding="utf-8")


def test_sha256_file(tmp_path):
    p = tmp_path / "a.bin"
    p.write_bytes(b"abc")
    assert sha256_file(p) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
