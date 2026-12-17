import json
import os
import sys
import types
from pathlib import Path

import pytest

from legendas.steps.base import StepError
from legendas.vad import SpeechSegment, detect_speech, load_speech, plan_speech_chunks


def spans(chunks):
    return [(round(c.start, 3), round(c.end, 3)) for c in chunks]


def test_close_segments_are_merged_into_one_chunk_with_padding():
    chunks = plan_speech_chunks([SpeechSegment(1.0, 3.0), SpeechSegment(3.5, 6.0), SpeechSegment(20.0, 22.0)], 100.0)
    assert spans(chunks) == [(0.7, 6.3), (19.7, 22.3)] and [c.index for c in chunks] == [1, 2]


def test_a_chunk_never_exceeds_the_window_when_it_can_be_split():
    segments = [SpeechSegment(0.0, 12.0), SpeechSegment(12.5, 24.5), SpeechSegment(25.0, 37.0)]
    chunks = plan_speech_chunks(segments, 100.0, max_len=30.0)
    assert len(chunks) == 2 and chunks[0].end - chunks[0].start <= 30.0 + 0.6


def test_a_single_long_segment_stays_in_one_chunk():
    [chunk] = plan_speech_chunks([SpeechSegment(10.0, 55.0)], 100.0)
    assert (round(chunk.start, 3), round(chunk.end, 3)) == (9.7, 55.3)


def test_padding_is_clamped_to_the_audio():
    [chunk] = plan_speech_chunks([SpeechSegment(0.1, 99.9)], 100.0)
    assert (chunk.start, chunk.end) == (0.0, 100.0)


def test_neighbouring_chunks_never_overlap():
    chunks = plan_speech_chunks([SpeechSegment(0.0, 20.0), SpeechSegment(21.7, 45.0)], 100.0, max_len=30.0, merge_gap=1.5)
    assert len(chunks) == 2 and chunks[0].end <= chunks[1].start


def test_unsorted_segments_are_sorted_and_empty_input_gives_nothing():
    chunks = plan_speech_chunks([SpeechSegment(50.0, 52.0), SpeechSegment(1.0, 2.0)], 100.0)
    assert [c.start < c.end for c in chunks] == [True, True] and chunks[0].start < chunks[1].start
    assert plan_speech_chunks([], 100.0) == []


def test_chunks_cover_only_speech_and_not_the_long_gaps():
    chunks = plan_speech_chunks([SpeechSegment(10.0, 12.0), SpeechSegment(500.0, 503.0)], 600.0)
    assert sum(c.end - c.start for c in chunks) < 10.0


# --- o detector (com o Silero falso: nenhuma mídia é fabricada) ---


def install_fake_silero(monkeypatch, segments):
    calls = {}

    def get_speech_timestamps(wav, model, **kwargs):
        calls["kwargs"], calls["wav"] = kwargs, wav
        return segments

    module = types.SimpleNamespace(load_silero_vad=lambda: "modelo", get_speech_timestamps=get_speech_timestamps)
    monkeypatch.setitem(sys.modules, "silero_vad", module)
    monkeypatch.setattr("legendas.vad._read_wav", lambda path: "audio-falso")
    return calls


def test_detect_speech_uses_the_documented_silero_settings(monkeypatch, tmp_path):
    calls = install_fake_silero(monkeypatch, [{"start": 1.0, "end": 3.5}, {"start": 10.0, "end": 11.0}])
    result = detect_speech(tmp_path / "audio.wav")
    assert result == [SpeechSegment(1.0, 3.5), SpeechSegment(10.0, 11.0)]
    assert calls["wav"] == "audio-falso"
    assert calls["kwargs"] == {
        "sampling_rate": 16000,
        "return_seconds": True,
        "min_speech_duration_ms": 250,
        "min_silence_duration_ms": 300,
        "speech_pad_ms": 100,
        "max_speech_duration_s": 30,
    }


def test_missing_silero_is_a_clear_error(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "silero_vad", None)
    with pytest.raises(StepError, match="detector de fala não está instalado"):
        detect_speech(tmp_path / "audio.wav")


class CountingDetector:
    def __init__(self, segments):
        self.segments, self.calls = segments, 0

    def __call__(self, audio):
        self.calls += 1
        return self.segments


def test_load_speech_caches_in_fala_json(tmp_path):
    (tmp_path / "audio.wav").write_text("audio-isca")
    detector = CountingDetector([SpeechSegment(1.0, 2.0)])
    assert load_speech(tmp_path, detector) == load_speech(tmp_path, detector) == [SpeechSegment(1.0, 2.0)]
    assert detector.calls == 1 and json.loads((tmp_path / "fala.json").read_text())["segments"] == [{"start": 1.0, "end": 2.0}]


def test_newer_audio_or_a_corrupt_cache_runs_the_detector_again(tmp_path):
    (tmp_path / "audio.wav").write_text("audio-isca")
    detector = CountingDetector([SpeechSegment(1.0, 2.0)])
    load_speech(tmp_path, detector)
    later = (tmp_path / "fala.json").stat().st_mtime + 10
    os.utime(tmp_path / "audio.wav", (later, later))
    load_speech(tmp_path, detector)
    assert detector.calls == 2
    (tmp_path / "fala.json").write_text("{")
    later += 10
    os.utime(tmp_path / "fala.json", (later, later))
    load_speech(tmp_path, detector)
    assert detector.calls == 3


@pytest.mark.film
def test_detect_speech_on_real_audio(real_audio, tmp_path):
    import subprocess

    wav = tmp_path / "audio.wav"
    subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-y", "-t", "180", "-i", str(real_audio), "-vn", "-ac", "1", "-ar", "16000", str(wav)], check=True, capture_output=True)
    segments = detect_speech(wav)
    assert all(a.start < a.end <= 180.5 for a in segments) and segments == sorted(segments, key=lambda s: s.start)
