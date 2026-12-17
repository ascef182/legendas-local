import os
import sys
import time

import pytest

from legendas.__main__ import main
from legendas.chunks import Chunk
from legendas.config import MUSIC_MODEL_REPO
from legendas.music import (
    MISSING_MUSIC_MODEL,
    MusicSpan,
    MusicWindow,
    cached_music,
    download_music_model,
    find_music_spans,
    instrumental_pieces,
    load_music,
    music_model_path,
    pick_sung_language,
    plan_sung_chunks,
    sung_spans,
    tag_music,
    windows_from_probabilities,
)
from legendas.steps.base import StepError
from legendas.transcript import Word


def win(start, speech=0.0, singing=0.0, music=0.0):
    return MusicWindow(float(start), speech, singing, music)


def test_window_covers_its_middle_five_seconds():
    spans = find_music_spans([win(100, music=0.8)])
    assert spans == [MusicSpan(102.5, 107.5, "instrumental")]


def test_adjacent_windows_merge_into_one_span():
    spans = find_music_spans([win(100, music=0.8), win(105, music=0.7), win(110, music=0.6)])
    assert spans == [MusicSpan(102.5, 117.5, "instrumental")]


def test_gap_splits_spans():
    spans = find_music_spans([win(100, music=0.8), win(105, music=0.1), win(110, music=0.8)])
    assert spans == [MusicSpan(102.5, 107.5, "instrumental"), MusicSpan(112.5, 117.5, "instrumental")]


def test_instrumental_needs_music_and_no_speech():
    assert find_music_spans([win(0, music=0.49)]) == []
    assert find_music_spans([win(0, music=0.9, speech=0.5)]) == []  # fala por cima da música não é instrumental
    assert find_music_spans([win(0, music=0.9, speech=0.49)]) != []


def test_speech_over_music_is_not_instrumental():
    assert find_music_spans([win(0, speech=0.8, music=0.8)]) == []


def test_sung_needs_singing_at_least_speech():
    assert find_music_spans([win(0, singing=0.4, speech=0.5, music=0.1)]) == []
    spans = find_music_spans([win(0, singing=0.4, speech=0.4, music=0.1)])
    assert spans == [MusicSpan(2.5, 7.5, "sung")]


def test_low_singing_alone_is_not_a_seed():
    assert find_music_spans([win(0, singing=0.14, music=0.9)]) == [MusicSpan(2.5, 7.5, "instrumental")]


def test_sung_span_extends_over_low_singing_neighbours():
    windows = [
        win(105, singing=0.04, music=0.6),
        win(110, singing=0.10, music=0.5),
        win(115, singing=0.15, music=0.6),
        win(120, singing=0.12, music=0.7),
        win(125, singing=0.44, music=0.8),
        win(130, singing=0.62, music=0.8),
        win(135, singing=0.02, music=0.5),
    ]
    spans = find_music_spans(windows)
    assert spans == [
        MusicSpan(107.5, 112.5, "instrumental"),
        MusicSpan(112.5, 137.5, "sung"),
        MusicSpan(137.5, 142.5, "instrumental"),
    ]


def test_low_singing_far_from_a_seed_stays_instrumental():
    windows = [win(0, singing=0.10, music=0.9), win(5, singing=0.09, music=0.9), win(10, singing=0.0, music=0.9)]
    assert [s.kind for s in find_music_spans(windows)] == ["instrumental"]


def test_sung_spans_filters_by_kind():
    spans = [MusicSpan(0, 5, "instrumental"), MusicSpan(10, 20, "sung")]
    assert sung_spans(spans) == [MusicSpan(10, 20, "sung")]


def test_instrumental_pieces_cut_around_words():
    spans = [MusicSpan(100.0, 140.0, "instrumental")]
    words = [Word("oi", 118.0, 118.5)]
    assert instrumental_pieces(spans, words) == [
        MusicSpan(100.0, 117.0, "instrumental"),
        MusicSpan(119.5, 140.0, "instrumental"),
    ]


def test_short_instrumental_pieces_are_dropped():
    spans = [MusicSpan(100.0, 107.0, "instrumental"), MusicSpan(200.0, 220.0, "instrumental")]
    words = [Word("a", 205.0, 206.0)]
    assert instrumental_pieces(spans, words) == [MusicSpan(207.0, 220.0, "instrumental")]


def test_instrumental_pieces_ignore_sung_spans_and_far_words():
    spans = [MusicSpan(0.0, 30.0, "sung"), MusicSpan(100.0, 120.0, "instrumental")]
    assert instrumental_pieces(spans, [Word("x", 5.0, 6.0)]) == [MusicSpan(100.0, 120.0, "instrumental")]


LABELS = {"Speech": 0, "Singing": 1, "Male singing": 2, "Female singing": 3, "Choir": 4, "Music": 5}


def test_windows_take_best_singing_label():
    windows = windows_from_probabilities([0.0, 5.0], [[0.1, 0.2, 0.7, 0.3, 0.1, 0.9], [0.8, 0.0, 0.0, 0.0, 0.0, 0.2]], LABELS)
    assert windows == [MusicWindow(0.0, 0.1, 0.7, 0.9), MusicWindow(5.0, 0.8, 0.0, 0.2)]


def test_windows_reject_a_model_without_the_needed_classes():
    with pytest.raises(StepError, match="Choir"):
        windows_from_probabilities([0.0], [[0.0] * 5], {k: v for k, v in LABELS.items() if k != "Choir"})


def _audio(job_dir):
    (job_dir / "audio.wav").write_bytes(b"RIFF")
    return job_dir / "audio.wav"


def test_load_music_caches_and_reuses(tmp_path):
    _audio(tmp_path)
    calls = []

    def tagger(audio):
        calls.append(audio)
        return [MusicWindow(0.0, 0.1, 0.2, 0.3)]

    assert load_music(tmp_path, tagger) == [MusicWindow(0.0, 0.1, 0.2, 0.3)]
    assert load_music(tmp_path, lambda audio: pytest.fail("não devia detectar de novo")) == [MusicWindow(0.0, 0.1, 0.2, 0.3)]
    assert calls == [tmp_path / "audio.wav"] and (tmp_path / "musica.json").exists()


def test_load_music_redetects_when_audio_is_newer(tmp_path):
    audio = _audio(tmp_path)
    load_music(tmp_path, lambda a: [MusicWindow(0.0, 0.0, 0.0, 0.1)])
    later = time.time() + 10
    os.utime(audio, (later, later))
    assert load_music(tmp_path, lambda a: [MusicWindow(0.0, 0.0, 0.0, 0.9)]) == [MusicWindow(0.0, 0.0, 0.0, 0.9)]


def test_load_music_ignores_a_broken_cache(tmp_path):
    _audio(tmp_path)
    (tmp_path / "musica.json").write_text("{não é json")
    assert load_music(tmp_path, lambda a: [MusicWindow(0.0, 0.0, 0.0, 0.5)]) == [MusicWindow(0.0, 0.0, 0.0, 0.5)]


def test_tag_music_reports_missing_model(tmp_path):
    with pytest.raises(StepError) as error:
        tag_music(tmp_path / "audio.wav", tmp_path / "nao-existe")
    assert str(error.value) == MISSING_MUSIC_MODEL
    assert "download-music-model" in MISSING_MUSIC_MODEL


def test_tag_music_reports_missing_package(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "transformers", None)  # faz o import falhar
    with pytest.raises(StepError, match="uv sync --extra music"):
        tag_music(tmp_path / "audio.wav", tmp_path)


def test_music_model_path(tmp_path):
    assert music_model_path(tmp_path) == tmp_path / "music-model"


def test_download_music_model_calls_snapshot_download(tmp_path, monkeypatch):
    hub = pytest.importorskip("huggingface_hub")
    calls = []
    monkeypatch.setattr(hub, "snapshot_download", lambda **kwargs: calls.append(kwargs))
    assert download_music_model(tmp_path) == tmp_path / "music-model"
    assert calls[0]["repo_id"] == MUSIC_MODEL_REPO and calls[0]["local_dir"] == tmp_path / "music-model"
    assert "model.safetensors" in calls[0]["allow_patterns"]


def test_cli_download_music_model(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LEGENDAS_ROOT", str(tmp_path))
    seen = []
    monkeypatch.setattr("legendas.music.download_music_model", lambda models_dir: seen.append(models_dir) or models_dir / "m")
    assert main(["download-music-model"]) == 0
    assert seen == [tmp_path / "models"] and str(tmp_path / "models" / "m") in capsys.readouterr().out


def test_cli_download_music_model_without_the_package(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LEGENDAS_ROOT", str(tmp_path))

    def missing(models_dir):
        raise ImportError("huggingface_hub")

    monkeypatch.setattr("legendas.music.download_music_model", missing)
    assert main(["download-music-model"]) == 1
    assert "uv sync --extra asr" in capsys.readouterr().err


def test_pick_sung_language_keeps_job_language_when_unclear():
    assert pick_sung_language({"pt": 0.4, "en": 0.5}, "pt") == "pt"  # inglês só um pouco à frente: não troca
    assert pick_sung_language({"pt": 0.5, "en": 0.2}, "pt") == "pt"


def test_pick_sung_language_switches_to_english_when_clear():
    assert pick_sung_language({"pt": 0.2, "en": 0.8}, "pt") == "en"
    assert pick_sung_language({"pt": 0.0, "en": 0.3}, "pt") == "en"


def test_pick_sung_language_never_switches_for_english_jobs():
    assert pick_sung_language({"pt": 0.9, "en": 0.1}, "en") == "en"


def test_pick_sung_language_without_numbers_keeps_job_language():
    assert pick_sung_language({}, "pt") == "pt"


def test_sung_chunks_pad_the_span_and_ignore_instrumental():
    spans = [MusicSpan(10.0, 20.0, "sung"), MusicSpan(50.0, 90.0, "instrumental")]
    assert plan_sung_chunks(spans, 600.0) == [Chunk(1, 9.0, 21.0)]


def test_sung_chunks_are_clamped_to_the_audio():
    assert plan_sung_chunks([MusicSpan(0.5, 5.0, "sung")], 5.5) == [Chunk(1, 0.0, 5.5)]


def test_overlapping_padded_spans_merge():
    spans = [MusicSpan(10.0, 20.0, "sung"), MusicSpan(21.5, 30.0, "sung")]
    assert plan_sung_chunks(spans, 600.0) == [Chunk(1, 9.0, 31.0)]


def test_long_sung_span_is_split_in_equal_parts_of_at_most_30_seconds():
    chunks = plan_sung_chunks([MusicSpan(100.0, 168.0, "sung")], 600.0)  # 70 s com folga
    assert [(c.index, c.start, c.end) for c in chunks] == [(1, 99.0, 122.333), (2, 122.333, 145.667), (3, 145.667, 169.0)]
    assert all(c.end - c.start <= 30.0 for c in chunks)


def test_no_sung_spans_no_chunks():
    assert plan_sung_chunks([], 600.0) == []


def test_cached_music_never_runs_the_tagger(tmp_path):
    assert cached_music(tmp_path) is None  # sem cache: nada de classificar aqui
    _audio(tmp_path)
    assert cached_music(tmp_path) is None
    load_music(tmp_path, lambda a: [MusicWindow(0.0, 0.1, 0.2, 0.3)])
    assert cached_music(tmp_path) == [MusicWindow(0.0, 0.1, 0.2, 0.3)]


def test_cached_music_works_when_the_audio_is_gone(tmp_path):
    _audio(tmp_path)
    load_music(tmp_path, lambda a: [MusicWindow(0.0, 0.1, 0.2, 0.3)])
    (tmp_path / "audio.wav").unlink()
    assert cached_music(tmp_path) == [MusicWindow(0.0, 0.1, 0.2, 0.3)]


def test_cached_music_ignores_a_stale_cache(tmp_path):
    audio = _audio(tmp_path)
    load_music(tmp_path, lambda a: [MusicWindow(0.0, 0.1, 0.2, 0.3)])
    later = time.time() + 10
    os.utime(audio, (later, later))
    assert cached_music(tmp_path) is None
