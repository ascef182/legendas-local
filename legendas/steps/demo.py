"""Etapa de teste: só mexe em texto. Serve para conferir a tela sem precisar de um filme."""

import time
from pathlib import Path

from legendas.jobs import Job
from legendas.steps.base import Progress, StepSpec

DELAY = 0.2  # segundos por passo


def demo_step(job: Job, job_dir: Path, progress: Progress) -> None:
    for i in range(1, 6):
        time.sleep(DELAY)
        progress.report(i / 5, f"Passo {i} de 5")
    (job_dir / "demo.txt").write_text("ok\n", encoding="utf-8")


SPEC = StepSpec(name="demo", number=0, label="Etapa de teste", heavy=False, run=demo_step)
