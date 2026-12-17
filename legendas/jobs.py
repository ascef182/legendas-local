"""Trabalhos: uma pasta por filme, com o estado de cada etapa em job.json."""

import dataclasses
import fcntl
import re
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from legendas.config import VIDEO_EXTENSIONS
from legendas.fsio import read_json, write_json_atomic

VARIANTS = ("pt-PT", "pt-BR", "en")
VARIANT_LABELS = {"pt-PT": "Português de Portugal", "pt-BR": "Português do Brasil", "en": "Inglês"}
STEP_STATUSES = ("pending", "running", "done", "error", "interrupted")


def slugify(name: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", ascii_text).strip("-").lower()
    return slug or "trabalho"


@dataclass
class StepState:
    status: str = "pending"
    progress: float = 0.0
    message: str = ""
    pid: int | None = None
    started_at: str | None = None
    finished_at: str | None = None


@dataclass
class Job:
    id: str
    name: str
    source_path: str | None
    variant: str
    created_at: str
    steps: dict[str, StepState] = field(default_factory=dict)
    media: dict = field(default_factory=dict)
    outputs: dict[str, str] = field(default_factory=dict)
    source_trashed: bool = False

    @property
    def language(self) -> str:
        return "en" if self.variant == "en" else "pt"

    def step(self, name: str) -> StepState:
        return self.steps.get(name, StepState())

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Job":
        data = dict(data)
        data["steps"] = {name: StepState(**state) for name, state in data.get("steps", {}).items()}
        return cls(**data)


class JobStore:
    def __init__(self, jobs_dir: Path):
        self.jobs_dir = Path(jobs_dir)

    def job_dir(self, job_id: str) -> Path:
        return self.jobs_dir / job_id

    def _json_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "job.json"

    def create(self, name: str, source_path: str | None, variant: str) -> Job:
        if variant not in VARIANTS:
            raise ValueError(f"Variante desconhecida: {variant}")
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        base = slugify(name)
        job_id, n = base, 1
        while True:
            try:
                self.job_dir(job_id).mkdir()
                break
            except FileExistsError:
                n += 1
                job_id = f"{base}-{n}"
        job = Job(
            id=job_id,
            name=name,
            source_path=source_path,
            variant=variant,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        self.save(job)
        return job

    def get(self, job_id: str) -> Job:
        path = self._json_path(job_id)
        if not path.exists():
            raise KeyError(job_id)
        return Job.from_dict(read_json(path))

    def save(self, job: Job) -> None:
        write_json_atomic(self._json_path(job.id), job.to_dict())

    def list(self) -> list[Job]:
        jobs = []
        if self.jobs_dir.exists():
            for path in sorted(self.jobs_dir.iterdir()):
                try:
                    jobs.append(self.get(path.name))
                except (OSError, ValueError, KeyError, TypeError):
                    continue  # pasta sem job.json legível: ignorar
        return sorted(jobs, key=lambda j: j.created_at, reverse=True)

    def lock_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / ".job.lock"

    @contextmanager
    def locked(self, job_id: str):
        """Trava entre processos: o servidor e o processo da etapa gravam no mesmo job.json."""
        with open(self.lock_path(job_id), "a") as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file, fcntl.LOCK_UN)

    def update_step(self, job_id: str, step: str, **fields) -> Job:
        if "status" in fields and fields["status"] not in STEP_STATUSES:
            raise ValueError(f"Estado desconhecido: {fields['status']}")
        with self.locked(job_id):
            job = self.get(job_id)
            job.steps[step] = dataclasses.replace(job.step(step), **fields)
            self.save(job)
        return job

    def update_job(self, job_id: str, **fields) -> Job:
        with self.locked(job_id):
            job = dataclasses.replace(self.get(job_id), **fields)
            self.save(job)
        return job


def list_source_videos(root: Path) -> list[Path]:
    """Vídeos direto na pasta raiz (sem entrar em subpastas), em ordem alfabética."""
    videos = [p for p in Path(root).iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS]
    return sorted(videos, key=lambda p: p.name.casefold())
