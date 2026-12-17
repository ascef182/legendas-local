"""Rotas da tela "Assistir": vídeo com busca, legendas em WebVTT, lista de falas e onda do áudio."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from legendas.jobs import JobStore
from legendas.media import run_capture
from legendas.steps.base import StepError
from legendas.subs.srt import parse_srt, srt_to_vtt
from legendas.transcript import load_transcript
from legendas.waveform import STEP_S, load_peaks

LANGUAGE_LABELS = {"en": "Inglês", "pt-BR": "Português do Brasil", "pt-PT": "Português de Portugal"}
_TRACK_FILE = re.compile(r"legenda_([A-Za-z][A-Za-z\-]*)\.srt")
_RANGE = re.compile(r"bytes=(\d*)-(\d*)")
CHUNK = 1024 * 1024


@dataclass(frozen=True)
class Track:
    id: str
    label: str
    filename: str


def list_tracks(job_dir: Path) -> list[Track]:
    """As legendas que existem na pasta: a original primeiro, depois os idiomas por id e a LSE por último."""
    tracks = []
    if (job_dir / "legenda.srt").is_file():
        tracks.append(Track("original", "Original", "legenda.srt"))
    others = []
    for path in job_dir.glob("legenda_*.srt"):
        match = _TRACK_FILE.fullmatch(path.name)
        if not match:
            continue
        code = match.group(1)
        if code.upper() == "LSE":
            others.append(Track("lse", "LSE", path.name))
        else:
            others.append(Track(code, LANGUAGE_LABELS.get(code, code), path.name))
    return tracks + sorted(others, key=lambda t: (t.id == "lse", t.id))  # idiomas por id; a LSE por último


def _file_response(path: Path, range_header: str | None, media_type: str) -> Response:
    """Entrega o arquivo inteiro ou um pedaço (cabeçalho Range), como o navegador precisa para pular no vídeo."""
    size = path.stat().st_size
    start, end, status = 0, size - 1, 200
    match = _RANGE.fullmatch((range_header or "").strip())
    if match and (match.group(1) or match.group(2)):
        first, last = match.groups()
        if first == "":
            start = max(size - int(last), 0)
        else:
            start = int(first)
            end = min(int(last), size - 1) if last else size - 1
        if start >= size or start > end:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        status = 206
    length = end - start + 1

    def pieces():
        with open(path, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(CHUNK, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    headers = {"Accept-Ranges": "bytes", "Content-Length": str(length)}
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return StreamingResponse(pieces(), status_code=status, media_type=media_type, headers=headers)


def create_watch_router(store: JobStore, render: Callable, run_cmd: Callable[[list[str]], str] = run_capture) -> APIRouter:
    router = APIRouter()

    def job_dir_or_none(job_id: str) -> Path | None:
        try:
            store.get(job_id)
        except KeyError:
            return None
        return store.job_dir(job_id)

    def not_found(message: str = "Não encontrado.") -> JSONResponse:
        return JSONResponse({"error": message}, status_code=404)

    def track_path(job_dir: Path, track_id: str) -> Path | None:
        for track in list_tracks(job_dir):
            if track.id == track_id:
                return job_dir / track.filename
        return None

    @router.get("/jobs/{job_id}/assistir")
    def watch_page(request: Request, job_id: str):
        job_dir = job_dir_or_none(job_id)
        if job_dir is None:
            return render(request, "missing.html", 404, message="Trabalho não encontrado.")
        job = store.get(job_id)
        return render(
            request,
            "watch.html",
            job=job,
            current_id=job.id,
            tracks=list_tracks(job_dir),
            has_preview=(job_dir / "preview.mp4").is_file(),
            has_audio=(job_dir / "audio.wav").is_file(),
            has_srt=(job_dir / "legenda.srt").is_file(),
        )

    @router.get("/jobs/{job_id}/media/preview.mp4")
    def preview(request: Request, job_id: str):
        job_dir = job_dir_or_none(job_id)
        if job_dir is None or not (job_dir / "preview.mp4").is_file():
            return not_found("A cópia leve do vídeo não existe.")
        return _file_response(job_dir / "preview.mp4", request.headers.get("range"), "video/mp4")

    @router.get("/jobs/{job_id}/subs/{track_id}.vtt")
    def subtitles_vtt(job_id: str, track_id: str):
        job_dir = job_dir_or_none(job_id)
        path = track_path(job_dir, track_id) if job_dir else None
        if path is None:
            return not_found("Legenda não encontrada.")
        text = srt_to_vtt(path.read_text(encoding="utf-8-sig"))
        return Response(text, media_type="text/vtt; charset=utf-8")

    @router.get("/api/jobs/{job_id}/cues/{track_id}.json")
    def cues(job_id: str, track_id: str):
        job_dir = job_dir_or_none(job_id)
        path = track_path(job_dir, track_id) if job_dir else None
        if path is None:
            return not_found("Legenda não encontrada.")
        parsed = parse_srt(path.read_text(encoding="utf-8-sig"))
        return [{"start": c.start, "end": c.end, "text": "\n".join(c.lines)} for c in parsed]

    @router.get("/api/jobs/{job_id}/waveform.json")
    def waveform(job_id: str):
        job_dir = job_dir_or_none(job_id)
        if job_dir is None or not (job_dir / "audio.wav").is_file():
            return not_found("O áudio ainda não foi extraído.")
        try:
            peaks = load_peaks(job_dir, run_cmd=run_cmd)
        except StepError as error:
            return JSONResponse({"error": str(error)}, status_code=503)
        return {"step_s": STEP_S, "peaks": peaks}

    @router.get("/api/jobs/{job_id}/words.json")
    def words(job_id: str):
        job_dir = job_dir_or_none(job_id)
        if job_dir is None:
            return not_found("Trabalho não encontrado.")
        try:
            transcript = load_transcript(job_dir / "transcricao.json")
        except (OSError, ValueError, KeyError, TypeError):
            return {"words": [], "flags": []}
        return {
            "words": [{"t": w.text, "s": w.start, "e": w.end} for w in transcript.words],
            "flags": [{"kind": f.kind, "start": f.start, "end": f.end} for f in transcript.flags],
        }

    return router
