"""Etapa 1: extrair o áudio (16 kHz, mono) e criar uma cópia leve do vídeo (480p) só para assistir."""

from pathlib import Path

from legendas.jobs import Job
from legendas.media import probe, run_with_progress
from legendas.steps.base import Progress, StepError, StepSpec, ensure_free_space, publish_output

AUDIO_TOLERANCE_S = 0.1
PREVIEW_TOLERANCE_S = 0.5


def build_extract_command(source: Path, audio_part: Path, preview_part: Path) -> list[str]:
    """Uma só leitura do filme, duas saídas. É uma lista (sem shell), então nomes com espaço e acento funcionam."""
    return [
        "ffmpeg", "-hide_banner", "-nostdin", "-y", "-progress", "pipe:1", "-nostats", "-i", str(source),
        "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-f", "wav", str(audio_part),
        "-map", "0:v:0", "-map", "0:a:0", "-vf", "scale=-2:480", "-c:v", "libx264", "-preset", "veryfast",
        "-crf", "28", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart",
        "-f", "mp4", str(preview_part),
    ]


def verify_durations(source_s: float, audio_s: float, preview_s: float) -> None:
    if abs(audio_s - source_s) > AUDIO_TOLERANCE_S:
        raise StepError(f"A duração do áudio ({audio_s:.2f} s) não bate com a do filme ({source_s:.2f} s).")
    if abs(preview_s - source_s) > PREVIEW_TOLERANCE_S:
        raise StepError(f"A duração da cópia leve ({preview_s:.2f} s) não bate com a do filme ({source_s:.2f} s).")


def estimate_extract_bytes(duration_s: float) -> int:
    """Áudio PCM 16 kHz/16 bits (32 kB/s) + cópia leve (cerca de 60 kB/s), com 50% de folga."""
    return int(duration_s * (16000 * 2 + 60_000) * 1.5)


def extract_step(job: Job, job_dir: Path, progress: Progress) -> None:
    if not job.source_path:
        raise StepError("Este trabalho não tem filme.")
    source = Path(job.source_path)
    if not source.exists():
        raise StepError(f"O arquivo do filme não está mais na pasta: {source.name}")
    info = probe(source)
    if not info.has_audio:
        raise StepError("O filme não tem faixa de áudio.")
    if not info.has_video:
        raise StepError("O arquivo não tem faixa de vídeo.")
    ensure_free_space(job_dir, estimate_extract_bytes(info.duration_s))

    audio_part, preview_part = job_dir / "audio.wav.part", job_dir / "preview.mp4.part"
    for leftover in (audio_part, preview_part):
        leftover.unlink(missing_ok=True)  # sobra de uma execução que foi morta
    try:
        run_with_progress(
            build_extract_command(source, audio_part, preview_part),
            info.duration_s,
            lambda fraction: progress.report(fraction * 0.95, "Extraindo o áudio e criando a cópia leve..."),
        )
        audio_s, preview_s = probe(audio_part).duration_s, probe(preview_part).duration_s
        verify_durations(info.duration_s, audio_s, preview_s)
        publish_output(progress.store, progress.job_id, audio_part, "audio.wav")
        publish_output(progress.store, progress.job_id, preview_part, "preview.mp4")
    finally:
        for part in (audio_part, preview_part):
            part.unlink(missing_ok=True)
    progress.store.update_job(
        progress.job_id,
        media={"duration_s": info.duration_s, "fps": info.fps, "audio_s": audio_s, "preview_s": preview_s},
    )
    progress.report(1.0, "Áudio e cópia leve prontos.")


SPEC = StepSpec(name="extract", number=1, label="Extrair áudio", heavy=True, run=extract_step)
