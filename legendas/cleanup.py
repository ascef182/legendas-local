"""Espaço em disco e mover o filme original para a Lixeira (só depois de conferir que nada se perde)."""

import os
from collections.abc import Callable
from pathlib import Path

import send2trash

from legendas.fsio import human_bytes  # noqa: F401  (reexportado: é daqui que a tela o usa)
from legendas.jobs import Job, JobStore
from legendas.steps.base import StepError
from legendas.steps.extract import verify_durations


def dir_size(path: Path) -> int:
    total = 0
    for folder, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(folder, name)).st_size
            except OSError:
                continue
    return total


def can_trash_original(job: Job, job_dir: Path) -> tuple[bool, str]:
    """(True, "") só se o áudio e a cópia leve existem e batem com a duração do original."""
    if job.source_trashed:
        return False, "O original já está na Lixeira."
    if not job.source_path:
        return False, "Este trabalho não tem filme."
    if not Path(job.source_path).exists():
        return False, "O original já não está na pasta."
    if not (job_dir / "audio.wav").exists():
        return False, "Falta o áudio."
    if not (job_dir / "preview.mp4").exists():
        return False, "Falta a cópia leve."
    try:
        verify_durations(job.media["duration_s"], job.media["audio_s"], job.media["preview_s"])
    except KeyError:
        return False, "Faltam as durações conferidas. Rode a etapa 1 de novo."
    except StepError as error:
        return False, str(error)
    return True, ""


def trash_original(store: JobStore, job_id: str, trasher: Callable[[str], None] = send2trash.send2trash) -> None:
    job = store.get(job_id)
    ok, reason = can_trash_original(job, store.job_dir(job_id))
    if not ok:
        raise StepError(reason)
    trasher(str(job.source_path))
    store.update_job(job_id, source_trashed=True)
