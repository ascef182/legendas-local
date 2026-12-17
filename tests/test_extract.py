import subprocess
from pathlib import Path

import pytest

from legendas.media import MediaInfo
from legendas.steps import extract
from legendas.steps.base import Progress, StepError, register, run_step
from legendas.steps.extract import build_extract_command, estimate_extract_bytes, extract_step, verify_durations


def test_extract_command_is_exact_and_shell_free():
    src = Path("/x/O Filme (2024) ção.mp4")
    assert build_extract_command(src, Path("/j/audio.wav.part"), Path("/j/preview.mp4.part")) == [
        "ffmpeg", "-hide_banner", "-nostdin", "-y", "-progress", "pipe:1", "-nostats", "-i", str(src),
        "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-f", "wav", "/j/audio.wav.part",
        "-map", "0:v:0", "-map", "0:a:0", "-vf", "scale=-2:480", "-c:v", "libx264", "-preset", "veryfast",
        "-crf", "28", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart",
        "-f", "mp4", "/j/preview.mp4.part",
    ]


def test_verify_durations_boundaries():
    verify_durations(100.0, 100.09, 100.0)
    verify_durations(100.0, 100.0, 100.49)
    with pytest.raises(StepError, match="áudio"):
        verify_durations(100.0, 100.11, 100.0)
    with pytest.raises(StepError, match="cópia leve"):
        verify_durations(100.0, 100.0, 100.51)


def test_estimate_extract_bytes():
    assert estimate_extract_bytes(6000.0) == int(6000.0 * 92_000 * 1.5)


# --- a etapa inteira, trocando só o ffmpeg e o ffprobe (nenhum vídeo é fabricado) ---


def fake_probe(durations, has_audio=True, has_video=True):
    def probe(path):
        return MediaInfo(durations.get(Path(path).name, 100.0), 23.976, has_audio, has_video)

    return probe


def fake_ffmpeg(cmd, total_s, on_fraction):
    on_fraction(0.5)
    Path(cmd[cmd.index("wav") + 1]).write_text("audio-isca")
    Path(cmd[-1]).write_text("preview-isca")


@pytest.fixture
def job_and_progress(store, tmp_path):
    src = tmp_path / "O Filme (2024) ção.mp4"
    src.write_text("texto-isca")
    job = store.create("Filme", str(src), "pt-PT")
    return job, Progress(store, job.id, "extract", min_interval=0)


def run_extract(store, job, progress):
    extract_step(store.get(job.id), store.job_dir(job.id), progress)


def test_step_publishes_outputs_cleans_parts_and_records_media(store, job_and_progress, monkeypatch):
    job, progress = job_and_progress
    monkeypatch.setattr(extract, "probe", fake_probe({"audio.wav.part": 100.04, "preview.mp4.part": 100.1}))
    monkeypatch.setattr(extract, "run_with_progress", fake_ffmpeg)
    run_extract(store, job, progress)
    job_dir = store.job_dir(job.id)
    assert (job_dir / "audio.wav").read_text() == "audio-isca" and (job_dir / "preview.mp4").read_text() == "preview-isca"
    assert list(job_dir.glob("*.part")) == []
    saved = store.get(job.id)
    assert saved.media == {"duration_s": 100.0, "fps": 23.976, "audio_s": 100.04, "preview_s": 100.1}
    assert {"audio.wav", "preview.mp4"} <= set(saved.outputs)
    assert (saved.step("extract").progress, saved.step("extract").message) == (1.0, "Áudio e cópia leve prontos.")


def test_step_without_audio_stream_gives_clear_error(store, job_and_progress, monkeypatch):
    job, progress = job_and_progress
    monkeypatch.setattr(extract, "probe", fake_probe({}, has_audio=False))
    with pytest.raises(StepError, match="O filme não tem faixa de áudio."):
        run_extract(store, job, progress)


def test_step_without_video_stream_gives_clear_error(store, job_and_progress, monkeypatch):
    job, progress = job_and_progress
    monkeypatch.setattr(extract, "probe", fake_probe({}, has_video=False))
    with pytest.raises(StepError, match="O arquivo não tem faixa de vídeo."):
        run_extract(store, job, progress)


def test_step_refuses_low_disk(store, job_and_progress, monkeypatch):
    job, progress = job_and_progress
    monkeypatch.setattr(extract, "probe", fake_probe({"filme.mp4": 6000.0}))
    real = extract.ensure_free_space
    monkeypatch.setattr(extract, "ensure_free_space", lambda path, needed: real(path, needed, free_bytes=lambda p: 1 * 1024**3))
    with pytest.raises(StepError, match="Espaço insuficiente"):
        run_extract(store, job, progress)


def test_mismatching_audio_duration_fails_and_leaves_no_files(store, job_and_progress, monkeypatch):
    job, progress = job_and_progress
    monkeypatch.setattr(extract, "probe", fake_probe({"audio.wav.part": 101.0}))
    monkeypatch.setattr(extract, "run_with_progress", fake_ffmpeg)
    with pytest.raises(StepError, match="áudio"):
        run_extract(store, job, progress)
    job_dir = store.job_dir(job.id)
    assert not (job_dir / "audio.wav").exists() and list(job_dir.glob("*.part")) == []


def test_leftover_parts_from_a_killed_run_are_discarded(store, job_and_progress, monkeypatch):
    job, progress = job_and_progress
    (store.job_dir(job.id) / "audio.wav.part").write_text("restos de uma execução morta")
    monkeypatch.setattr(extract, "probe", fake_probe({"audio.wav.part": 100.0}))
    monkeypatch.setattr(extract, "run_with_progress", fake_ffmpeg)
    run_extract(store, job, progress)
    assert (store.job_dir(job.id) / "audio.wav").read_text() == "audio-isca"


def test_job_without_film_or_with_missing_file_gives_clear_errors(store, tmp_path):
    no_film = store.create("sem", None, "en")
    with pytest.raises(StepError, match="Este trabalho não tem filme."):
        run_extract(store, no_film, Progress(store, no_film.id, "extract"))
    gone = store.create("sumiu", str(tmp_path / "sumiu.mp4"), "en")
    with pytest.raises(StepError, match="não está mais na pasta"):
        run_extract(store, gone, Progress(store, gone.id, "extract"))


@pytest.mark.film
def test_extract_on_real_film(real_film, store, registry):
    register(extract.SPEC)
    job = store.create("Teste real", str(real_film), "pt-PT")
    run_step(store, job.id, "extract")
    saved, job_dir = store.get(job.id), store.job_dir(job.id)
    assert saved.step("extract").status == "done", saved.step("extract").message
    assert (job_dir / "audio.wav").exists() and (job_dir / "preview.mp4").exists()
    assert abs(saved.media["audio_s"] - saved.media["duration_s"]) < 0.1
    height = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=height", "-of", "csv=p=0", str(job_dir / "preview.mp4")],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert height == "480"
