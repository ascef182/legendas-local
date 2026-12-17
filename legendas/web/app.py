"""Rotas do app: lista de trabalhos, criar trabalho, etapas de cada trabalho."""

import dataclasses
import re
import shutil
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from legendas.cleanup import can_trash_original, dir_size, human_bytes, trash_original
from legendas import opener as default_opener
from legendas.config import Settings, load_settings
from legendas.jobs import VARIANT_LABELS, VARIANTS, Job, JobStore, list_source_videos
from legendas.runner import HeavyStepBusy, Runner, StepAlreadyRunning
from legendas.steps import load_builtin_steps
from legendas.steps.base import StepError, get_spec
from legendas.fsio import read_json
from legendas.transcript import load_transcript
from legendas.web.watch import create_watch_router, list_tracks

WEB_DIR = Path(__file__).resolve().parent

# Etapas na ordem do documento de design: (número, nome interno, rótulo). Sem nome interno = ainda não existe.
STEP_LAYOUT = [
    (1, "extract", "Extrair áudio"),
    (2, "transcribe", "Transcrever"),
    (3, None, "Alinhar lista ao áudio"),
    (4, "assemble", "Montar legendas"),
    (5, "timecode", "Marcar timecode"),
    (6, None, "Traduzir"),
    (7, None, "LSE"),
]
STATUS_LABELS = {
    "pending": "pendente",
    "running": "rodando",
    "done": "feito",
    "error": "erro",
    "interrupted": "interrompido",
}


def _registered(name: str | None) -> bool:
    if name is None:
        return False
    try:
        get_spec(name)
    except KeyError:
        return False
    return True


def step_rows(job: Job) -> list[dict]:
    layout = list(STEP_LAYOUT)
    if _registered("demo"):
        layout.insert(0, (0, "demo", get_spec("demo").label))
    rows = []
    for number, name, label in layout:
        state = job.step(name) if name else job.step("")
        rows.append(
            {
                "number": number,
                "name": name,
                "label": label,
                "runnable": _registered(name),
                "status": state.status,
                "status_label": STATUS_LABELS[state.status],
                "percent": round(state.progress * 100),
                "message": state.message,
            }
        )
    return rows


FLAG_LABELS = {"repetition": "repetição", "fast_speech": "fala rápida demais", "long_word": "palavra esticada", "language": "outro idioma"}


def clock(seconds: float) -> str:
    total = int(seconds)
    return f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"


def transcript_info(job_dir: Path) -> dict | None:
    """Resumo da transcrição para a tela: quantas palavras e quais trechos foram marcados para revisão."""
    path = job_dir / "transcricao.json"
    if not path.exists():
        return None
    try:
        transcript = load_transcript(path)
    except (OSError, ValueError, KeyError, TypeError):
        return {"error": "Não consegui ler a transcrição."}
    n_words, n_flags = len(transcript.words), len(transcript.flags)
    summary = (
        f"{n_words} {'palavra' if n_words == 1 else 'palavras'} · "
        f"{n_flags} {'trecho marcado' if n_flags == 1 else 'trechos marcados'} para revisão"
    )
    flags = [
        {"label": FLAG_LABELS.get(f.kind, f.kind), "start": clock(f.start), "end": clock(f.end), "part": f.part}
        for f in transcript.flags
    ]
    return {"summary": summary, "flags": flags}

SUBTITLE_NAME = re.compile(r"legenda[\w.\- ]*\.(srt|txt)")


def _read_report(path: Path) -> dict | None:
    try:
        return read_json(path)
    except (OSError, ValueError):
        return None


def result_files(job_dir: Path) -> dict:
    """Os arquivos de legenda que já existem e o resumo de cada um, para a tela."""
    info: dict = {"txt": None, "srt": None}
    if (job_dir / "legenda.txt").is_file():
        report = _read_report(job_dir / "legenda_relatorio.json") or {}
        summary = f"{report['cues']} legendas" if "cues" in report else "legenda.txt pronto"
        if report.get("too_long"):
            summary += f" · {report['too_long']} com linha longa demais"
        info["txt"] = summary
    if (job_dir / "legenda.srt").is_file():
        report = _read_report(job_dir / "legenda_srt_relatorio.json") or {}
        summary = "legenda.srt pronto"
        if "cues" in report:
            soft = report.get("soft", {})
            summary = f"{report['cues']} legendas · {soft.get('cps', 0)} com velocidade alta · {soft.get('short', 0)} curtas demais"
            if report.get("interpolated"):
                summary += f" · {report['interpolated']} com tempo estimado"
            if report.get("rule_violations"):
                summary += f" · {report['rule_violations']} fora das regras de texto"
        info["srt"] = summary
    return info


def create_app(
    settings: Settings | None = None,
    runner: Runner | None = None,
    opener: Callable | None = None,
    trasher: Callable[[str], None] | None = None,
    peaks_run_cmd: Callable[[list[str]], str] | None = None,
) -> FastAPI:
    settings = settings or load_settings()
    store = JobStore(settings.jobs_dir)
    load_builtin_steps()
    runner = runner or Runner(store)
    runner.reconcile()  # etapas "rodando" sem processo viram "interrompido"

    app = FastAPI(title="Legendas Local")
    opener = opener or default_opener  # tem open_in_subtitle_edit(path) e open_file(path)
    app.state.settings, app.state.store, app.state.runner, app.state.opener = settings, store, runner, opener
    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")
    templates = Jinja2Templates(directory=WEB_DIR / "templates")

    def render(request: Request, template: str, status_code: int = 200, **context):
        context.setdefault("jobs", store.list())
        context.setdefault("current_id", None)
        context.setdefault("message", None)
        return templates.TemplateResponse(request, template, context, status_code=status_code)

    app.include_router(create_watch_router(store, render, **({"run_cmd": peaks_run_cmd} if peaks_run_cmd else {})))

    def job_page(request: Request, job_id: str, message: str | None = None, status_code: int = 200):
        try:
            job = store.get(job_id)
        except KeyError:
            return render(request, "missing.html", status_code=404, message="Trabalho não encontrado.")
        source_name = Path(job.source_path).name if job.source_path else None
        source_missing = bool(job.source_path) and not Path(job.source_path).exists()
        can_trash, trash_reason = can_trash_original(job, store.job_dir(job_id))
        return render(
            request,
            "job.html",
            status_code=status_code,
            job=job,
            current_id=job.id,
            variant_label=VARIANT_LABELS[job.variant],
            steps=step_rows(job),
            source_name=source_name,
            source_missing=source_missing,
            transcript=transcript_info(store.job_dir(job_id)),
            files=result_files(store.job_dir(job_id)),
            can_watch=(store.job_dir(job_id) / "preview.mp4").is_file() and bool(list_tracks(store.job_dir(job_id))),
            disk_free=human_bytes(shutil.disk_usage(settings.root).free),
            job_size=human_bytes(dir_size(store.job_dir(job_id))),
            can_trash=can_trash,
            trash_reason=trash_reason,
            message=message,
        )

    def new_page(request: Request, message: str | None = None, status_code: int = 200):
        return render(
            request,
            "new.html",
            status_code=status_code,
            videos=[p.name for p in list_source_videos(settings.root)],
            variants=[(v, VARIANT_LABELS[v]) for v in VARIANTS],
            demo_mode=_registered("demo"),
            root=str(settings.root),
            message=message,
        )

    @app.get("/")
    def index(request: Request):
        jobs = store.list()
        if jobs:
            return RedirectResponse(f"/jobs/{jobs[0].id}", status_code=303)
        return render(request, "index.html")

    @app.get("/novo")
    def new_form(request: Request):
        return new_page(request)

    @app.post("/novo")
    def create_job(request: Request, name: str = Form(""), source: str = Form(""), variant: str = Form("")):
        name = name.strip()
        if not name:
            return new_page(request, "Escolha um nome para o trabalho.", 422)
        if variant not in VARIANTS:
            return new_page(request, "Escolha o idioma e a variante do filme.", 422)
        videos = {p.name: p for p in list_source_videos(settings.root)}
        if source:
            if source not in videos:
                return new_page(request, "Escolha um filme da lista.", 422)
            source_path = str(videos[source])
        elif _registered("demo"):
            source_path = None
        else:
            return new_page(request, "Escolha um filme da lista.", 422)
        job = store.create(name, source_path, variant)
        return RedirectResponse(f"/jobs/{job.id}", status_code=303)

    @app.get("/jobs/{job_id}")
    def job_view(request: Request, job_id: str):
        return job_page(request, job_id)

    @app.post("/jobs/{job_id}/steps/{step}/start")
    def start_step(request: Request, job_id: str, step: str):
        try:
            store.get(job_id)
        except KeyError:
            return job_page(request, job_id)
        try:
            runner.start(job_id, step)
        except KeyError:
            return job_page(request, job_id, "Etapa desconhecida.", 404)
        except (HeavyStepBusy, StepAlreadyRunning) as error:
            return job_page(request, job_id, str(error), 409)
        except StepError as error:
            return job_page(request, job_id, str(error), 422)
        return RedirectResponse(f"/jobs/{job_id}", status_code=303)

    @app.post("/jobs/{job_id}/steps/{step}/cancel")
    def cancel_step(request: Request, job_id: str, step: str):
        try:
            store.get(job_id)
        except KeyError:
            return job_page(request, job_id)
        runner.cancel(job_id, step)
        return RedirectResponse(f"/jobs/{job_id}", status_code=303)

    @app.post("/jobs/{job_id}/original/trash")
    def trash_job_original(request: Request, job_id: str, confirm: str = Form("")):
        try:
            store.get(job_id)
        except KeyError:
            return job_page(request, job_id)
        if confirm != "sim":
            return job_page(request, job_id, "Confirme para mover o original para a Lixeira.", 400)
        try:
            if trasher is None:
                trash_original(store, job_id)
            else:
                trash_original(store, job_id, trasher=trasher)
        except StepError as error:
            return job_page(request, job_id, str(error), 422)
        return RedirectResponse(f"/jobs/{job_id}", status_code=303)

    def open_route(request: Request, job_id: str, name: str, only_srt: bool, action):
        try:
            store.get(job_id)
        except KeyError:
            return job_page(request, job_id)
        job_dir = store.job_dir(job_id)
        pattern_ok = SUBTITLE_NAME.fullmatch(name) is not None and (name.endswith(".srt") or not only_srt)
        if not pattern_ok or not (job_dir / name).is_file():
            return job_page(request, job_id, "Arquivo inválido.", 400)
        result = action(job_dir / name)
        if not result.ok:
            return job_page(request, job_id, result.message)
        return RedirectResponse(f"/jobs/{job_id}", status_code=303)

    @app.post("/jobs/{job_id}/open-subtitle-edit")
    def open_subtitle_edit(request: Request, job_id: str, file: str = Form("")):
        return open_route(request, job_id, file, True, lambda path: opener.open_in_subtitle_edit(path))

    @app.post("/jobs/{job_id}/open-file")
    def open_any_file(request: Request, job_id: str, file: str = Form("")):
        return open_route(request, job_id, file, False, lambda path: opener.open_file(path))

    @app.get("/api/jobs/{job_id}")
    def job_api(job_id: str):
        try:
            job = store.get(job_id)
        except KeyError:
            return JSONResponse({"error": "Trabalho não encontrado."}, status_code=404)
        steps = {row["name"]: dataclasses.asdict(job.step(row["name"])) for row in step_rows(job) if row["name"]}
        return {"steps": steps, "disk_free_bytes": shutil.disk_usage(settings.root).free}

    return app
