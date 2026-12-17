import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from legendas.steps.base import StepError
from legendas.transcript import Flag, Transcript, Word, save_transcript
from legendas.waveform import STEP_S, build_peaks_command, load_peaks, parse_peaks
from legendas.web.app import create_app

PEAKS_TEXT = (
    "frame:0    pts:0       pts_time:0\n"
    "lavfi.astats.Overall.Peak_level=-inf\n"
    "frame:1    pts:1600    pts_time:0.1\n"
    "lavfi.astats.Overall.Peak_level=-6.0206\n"
    "frame:2    pts:3200    pts_time:0.2\n"
    "lavfi.astats.Overall.Peak_level=0.0\n"
)


def test_step_is_a_tenth_of_a_second():
    assert STEP_S == 0.1


def test_peaks_command_is_exact():
    assert build_peaks_command(Path("/j/audio.wav")) == [
        "ffmpeg", "-hide_banner", "-nostdin", "-i", "/j/audio.wav",
        "-af", "asetnsamples=n=1600:p=0,astats=metadata=1:reset=1,ametadata=print:key=lavfi.astats.Overall.Peak_level:file=-",
        "-f", "null", "-",
    ]


def test_parse_peaks_turns_decibels_into_zero_to_one():
    assert parse_peaks(PEAKS_TEXT) == [0.0, pytest.approx(0.5, abs=1e-3), 1.0]


def test_parse_peaks_ignores_other_lines_and_clamps_above_zero_db():
    assert parse_peaks("ruído\nlavfi.astats.Overall.Peak_level=3.0\nmais ruído\n") == [1.0]
    assert parse_peaks("nada aqui") == []


class CountingRun:
    def __init__(self, text=PEAKS_TEXT):
        self.text, self.calls = text, 0

    def __call__(self, cmd):
        self.calls += 1
        return self.text


def make_audio(job_dir):
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "audio.wav").write_text("audio-isca")


def test_load_peaks_caches_in_ondas_json(tmp_path):
    make_audio(tmp_path)
    run = CountingRun()
    first = load_peaks(tmp_path, run_cmd=run)
    second = load_peaks(tmp_path, run_cmd=run)
    assert first == second and len(first) == 3 and run.calls == 1
    assert json.loads((tmp_path / "ondas.json").read_text())["step_s"] == 0.1


def test_newer_audio_recomputes_the_cache(tmp_path):
    make_audio(tmp_path)
    run = CountingRun()
    load_peaks(tmp_path, run_cmd=run)
    later = (tmp_path / "ondas.json").stat().st_mtime + 10
    os.utime(tmp_path / "audio.wav", (later, later))
    load_peaks(tmp_path, run_cmd=run)
    assert run.calls == 2


def test_corrupt_cache_is_recomputed(tmp_path):
    make_audio(tmp_path)
    (tmp_path / "ondas.json").write_text("{")
    later = (tmp_path / "audio.wav").stat().st_mtime + 10
    os.utime(tmp_path / "ondas.json", (later, later))
    run = CountingRun()
    assert len(load_peaks(tmp_path, run_cmd=run)) == 3 and run.calls == 1


# --- rotas ---


@pytest.fixture
def wave_client(settings, runner, registry):
    run = CountingRun()
    return TestClient(create_app(settings, runner, peaks_run_cmd=run)), run


@pytest.fixture
def job_dir(wave_client, store, root):
    (root / "a.mp4").write_text("filme-isca")
    wave_client[0].post("/novo", data={"name": "X", "source": "a.mp4", "variant": "pt-PT"})
    return store.job_dir("x")


def test_waveform_route(wave_client, job_dir):
    client, run = wave_client
    make_audio(job_dir)
    data = client.get("/api/jobs/x/waveform.json").json()
    assert data["step_s"] == 0.1 and data["peaks"] == [0.0, pytest.approx(0.5, abs=1e-3), 1.0]
    client.get("/api/jobs/x/waveform.json")
    assert run.calls == 1  # a segunda vez vem do cache


def test_waveform_route_without_audio_and_unknown_job_are_404(wave_client, job_dir):
    client, _ = wave_client
    assert client.get("/api/jobs/x/waveform.json").status_code == 404
    assert client.get("/api/jobs/nada/waveform.json").status_code == 404


def test_waveform_route_reports_an_ffmpeg_failure(settings, runner, registry, store, root):
    def boom(cmd):
        raise StepError("O ffmpeg falhou (código 1): erro de teste")

    client = TestClient(create_app(settings, runner, peaks_run_cmd=boom))
    (root / "a.mp4").write_text("filme-isca")
    client.post("/novo", data={"name": "X", "source": "a.mp4", "variant": "pt-PT"})
    make_audio(store.job_dir("x"))
    r = client.get("/api/jobs/x/waveform.json")
    assert r.status_code == 503 and "erro de teste" in r.json()["error"]


def test_words_route(wave_client, job_dir):
    client, _ = wave_client
    save_transcript(
        Transcript("pt", "pt-PT", 60.0, [Word("Olá,", 1.0, 1.4), Word("mundo.", 1.5, 2.0)], [Flag("repetition", 10.0, 12.0, 1, "x")]),
        job_dir / "transcricao.json",
    )
    data = client.get("/api/jobs/x/words.json").json()
    assert data["words"] == [{"t": "Olá,", "s": 1.0, "e": 1.4}, {"t": "mundo.", "s": 1.5, "e": 2.0}]
    assert data["flags"] == [{"kind": "repetition", "start": 10.0, "end": 12.0}]


def test_words_route_is_empty_without_a_transcript_and_survives_a_broken_one(wave_client, job_dir):
    client, _ = wave_client
    assert client.get("/api/jobs/x/words.json").json() == {"words": [], "flags": []}
    (job_dir / "transcricao.json").write_text("{")
    assert client.get("/api/jobs/x/words.json").json() == {"words": [], "flags": []}
    assert client.get("/api/jobs/nada/words.json").status_code == 404
