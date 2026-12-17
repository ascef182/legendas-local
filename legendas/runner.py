"""Dispara cada etapa como um processo separado e cuida de travas, cancelamento e órfãos."""

import dataclasses
import os
import signal
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from legendas.jobs import JobStore
from legendas.steps.base import StepError, get_spec

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class HeavyStepBusy(Exception):
    """Já existe uma etapa pesada rodando (um trabalho pesado por vez)."""


class StepAlreadyRunning(Exception):
    """Esta etapa deste trabalho já está rodando."""


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Runner:
    def __init__(
        self,
        store: JobStore,
        spawn: Callable = subprocess.Popen,
        python: str = sys.executable,
        caffeinate: bool = True,
    ):
        self.store = store
        self._spawn = spawn
        self._python = python
        self._caffeinate = caffeinate

    def start(self, job_id: str, step: str) -> int:
        spec = get_spec(step)
        job = self.store.get(job_id)
        job_dir = self.store.job_dir(job_id)
        state = job.step(step)
        if state.status == "running" and state.pid is not None and pid_alive(state.pid):
            raise StepAlreadyRunning(f"A etapa '{spec.label}' já está rodando.")
        missing = [name for name in spec.requires if not (job_dir / name).exists()]
        if missing:
            raise StepError(f"Falta: {', '.join(missing)}. Rode a etapa anterior.")
        if spec.heavy and self._heavy_step_running():
            raise HeavyStepBusy("Já há uma etapa pesada rodando. Espere ela terminar ou cancele.")

        logs = job_dir / "logs"
        logs.mkdir(exist_ok=True)
        self.store.update_step(
            job_id, step, status="running", progress=0.0, message="", pid=None, started_at=_now_iso(), finished_at=None
        )
        command = [self._python, "-m", "legendas", "run-step", str(job_dir), step]
        if self._caffeinate:
            command = ["caffeinate", "-i", *command]  # mantém o Mac acordado enquanto a etapa roda
        with open(logs / f"{step}.log", "a") as log_file:
            try:
                process = self._spawn(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=log_file,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                    cwd=PROJECT_ROOT,
                )
            except OSError as error:
                self.store.update_step(
                    job_id, step, status="error", message=f"Não consegui iniciar a etapa: {error}", finished_at=_now_iso()
                )
                raise
        # O filho pode já ter terminado: só grava o pid se a etapa ainda estiver "rodando" sem pid.
        with self.store.locked(job_id):
            job = self.store.get(job_id)
            current = job.step(step)
            if current.status == "running" and current.pid is None:
                job.steps[step] = dataclasses.replace(current, pid=process.pid)
                self.store.save(job)
        return process.pid

    def cancel(self, job_id: str, step: str) -> None:
        state = self.store.get(job_id).step(step)
        if state.status != "running":
            return
        if state.pid is not None:
            try:
                os.killpg(os.getpgid(state.pid), signal.SIGTERM)
            except ProcessLookupError:
                pass  # o processo já tinha acabado
        self.store.update_step(
            job_id, step, status="interrupted", message="Cancelado por você.", pid=None, finished_at=_now_iso()
        )

    def reconcile(self) -> None:
        """Etapas marcadas como 'rodando' cujo processo não existe mais viram 'interrompido'."""
        for job in self.store.list():
            for step, state in job.steps.items():
                if state.status == "running" and (state.pid is None or not pid_alive(state.pid)):
                    self.store.update_step(
                        job.id,
                        step,
                        status="interrupted",
                        message="Interrompido: o processo terminou sem concluir.",
                        pid=None,
                        finished_at=_now_iso(),
                    )

    def _heavy_step_running(self) -> bool:
        for job in self.store.list():
            for step, state in job.steps.items():
                if state.status != "running" or state.pid is None or not pid_alive(state.pid):
                    continue
                try:
                    if get_spec(step).heavy:
                        return True
                except KeyError:
                    continue
        return False
