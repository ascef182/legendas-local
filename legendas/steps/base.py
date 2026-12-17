"""Base das etapas: registro, progresso, execução e publicação segura de arquivos."""

import os
import shutil
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from legendas.config import MIN_FREE_BYTES
from legendas.fsio import human_bytes, sha256_file
from legendas.jobs import Job, JobStore


class StepError(Exception):
    """Erro esperado de uma etapa; a mensagem (em português) é mostrada na tela."""


class Progress:
    def __init__(
        self,
        store: JobStore,
        job_id: str,
        step: str,
        min_interval: float = 0.5,
        now: Callable[[], float] = time.monotonic,
    ):
        self.store = store
        self.job_id = job_id
        self.step = step
        self._min_interval = min_interval
        self._now = now
        self._last: float | None = None

    def report(self, fraction: float, message: str = "") -> None:
        fraction = min(1.0, max(0.0, fraction))
        t = self._now()
        if fraction < 1.0 and self._last is not None and t - self._last < self._min_interval:
            return
        self._last = t
        self.store.update_step(self.job_id, self.step, progress=fraction, message=message)


StepFn = Callable[[Job, Path, Progress], None]


@dataclass(frozen=True)
class StepSpec:
    name: str
    number: int
    label: str
    heavy: bool
    run: StepFn
    requires: tuple[str, ...] = ()


_REGISTRY: dict[str, StepSpec] = {}


def register(spec: StepSpec) -> None:
    _REGISTRY[spec.name] = spec


def get_spec(name: str) -> StepSpec:
    return _REGISTRY[name]


def all_specs() -> list[StepSpec]:
    return sorted(_REGISTRY.values(), key=lambda s: s.number)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def run_step(store: JobStore, job_id: str, step: str) -> None:
    spec = get_spec(step)
    job_dir = store.job_dir(job_id)
    store.update_step(
        job_id, step, status="running", progress=0.0, message="", pid=os.getpid(), started_at=_now_iso(), finished_at=None
    )
    progress = Progress(store, job_id, step)
    try:
        spec.run(store.get(job_id), job_dir, progress)
    except StepError as error:
        store.update_step(job_id, step, status="error", message=str(error), pid=None, finished_at=_now_iso())
        return
    except Exception as error:
        log = job_dir / "logs" / f"{step}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"--- {_now_iso()}\n{traceback.format_exc()}\n")
        store.update_step(
            job_id, step, status="error", message=f"Erro inesperado: {error}", pid=None, finished_at=_now_iso()
        )
        return
    store.update_step(job_id, step, status="done", progress=1.0, pid=None, finished_at=_now_iso())


def publish_output(store: JobStore, job_id: str, tmp_path: Path, relpath: str) -> None:
    """Troca `relpath` pelo arquivo novo; se Pam (ou outra coisa) mexeu no antigo, guarda uma cópia antes."""
    job_dir = store.job_dir(job_id)
    target = job_dir / relpath
    if not target.resolve().is_relative_to(job_dir.resolve()):
        raise ValueError(f"Caminho fora da pasta do trabalho: {relpath}")
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        recorded = store.get(job_id).outputs.get(relpath)
        if recorded is None or sha256_file(target) != recorded:
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            backup = target.with_name(f"{target.stem}.anterior-{stamp}{target.suffix}")
            n = 2
            while backup.exists():
                backup = target.with_name(f"{target.stem}.anterior-{stamp}-{n}{target.suffix}")
                n += 1
            target.rename(backup)
    os.replace(tmp_path, target)
    outputs = {**store.get(job_id).outputs, relpath: sha256_file(target)}
    store.update_job(job_id, outputs=outputs)


def _free_bytes(path: Path) -> int:
    return shutil.disk_usage(path).free


def ensure_free_space(path: Path, needed_bytes: int, free_bytes: Callable[[Path], int] = _free_bytes) -> None:
    free = free_bytes(path)
    if free - needed_bytes < MIN_FREE_BYTES:
        raise StepError(
            f"Espaço insuficiente: livre {human_bytes(free)}, a etapa precisa de {human_bytes(needed_bytes)} "
            f"e o app mantém {human_bytes(MIN_FREE_BYTES)} de reserva."
        )
