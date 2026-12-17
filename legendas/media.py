"""Funções de mídia: ler o arquivo com ffprobe e rodar o ffmpeg acompanhando o progresso."""

import json
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from legendas.steps.base import StepError

MISSING_FFMPEG = "{tool} não encontrado. Instale o ffmpeg: brew install ffmpeg"


@dataclass(frozen=True)
class MediaInfo:
    duration_s: float
    fps: float
    has_audio: bool
    has_video: bool


def _valid_frame_rate(text: str) -> float | None:
    try:
        if "/" in text:
            numerator, denominator = (float(part) for part in text.split("/"))
            value = numerator / denominator
        else:
            value = float(text)
    except (ValueError, ZeroDivisionError):
        return None
    return value if value > 0 else None


def parse_frame_rate(text: str) -> float:
    """'24000/1001' → 23.976…; qualquer valor inválido volta para 24.0."""
    return _valid_frame_rate(text) or 24.0


def parse_ffprobe(json_text: str) -> MediaInfo:
    try:
        data = json.loads(json_text)
        duration = float(data["format"]["duration"])
    except (ValueError, KeyError, TypeError):
        raise StepError("Não consegui ler a duração do arquivo de vídeo.") from None
    if duration <= 0:
        raise StepError("Não consegui ler a duração do arquivo de vídeo.")
    streams = data.get("streams", [])
    video = [s for s in streams if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")]
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    fps = 24.0
    if video:
        rates = (_valid_frame_rate(video[0].get(key, "0/0")) for key in ("avg_frame_rate", "r_frame_rate"))
        fps = next((rate for rate in rates if rate), 24.0)
    return MediaInfo(duration_s=duration, fps=fps, has_audio=has_audio, has_video=bool(video))


def probe(path: Path) -> MediaInfo:
    command = ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)]
    try:
        result = subprocess.run(command, capture_output=True, text=True)
    except FileNotFoundError:
        raise StepError(MISSING_FFMPEG.format(tool="ffprobe")) from None
    if result.returncode != 0:
        detail = (result.stderr.strip().splitlines() or ["erro desconhecido"])[-1]
        raise StepError(f"Não consegui ler o arquivo de vídeo: {detail}")
    return parse_ffprobe(result.stdout)


def parse_progress_line(line: str) -> float | None:
    """Segundos já processados, a partir de uma linha de `-progress` do ffmpeg (microssegundos)."""
    for key in ("out_time_us=", "out_time_ms="):
        if line.startswith(key):
            try:
                return int(line[len(key):]) / 1_000_000
            except ValueError:
                return None
    return None


def _tail(file) -> str:
    file.seek(0)
    return " | ".join(file.read().strip().splitlines()[-5:])


def run_with_progress(cmd: list[str], total_s: float, on_fraction: Callable[[float], None]) -> None:
    with tempfile.TemporaryFile("w+") as errors:
        try:
            process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=errors, text=True)
        except FileNotFoundError:
            raise StepError(MISSING_FFMPEG.format(tool=cmd[0])) from None
        assert process.stdout is not None
        for line in process.stdout:
            seconds = parse_progress_line(line.strip())
            if seconds is not None and total_s > 0:
                on_fraction(min(1.0, seconds / total_s))
        code = process.wait()
        if code != 0:
            raise StepError(f"O {cmd[0]} falhou (código {code}): {_tail(errors)}")


def run_capture(cmd: list[str]) -> str:
    try:
        result = subprocess.run(cmd, capture_output=True, text=True)
    except FileNotFoundError:
        raise StepError(MISSING_FFMPEG.format(tool=cmd[0])) from None
    if result.returncode != 0:
        tail = " | ".join(result.stderr.strip().splitlines()[-5:])
        raise StepError(f"O {cmd[0]} falhou (código {result.returncode}): {tail}")
    return result.stdout + result.stderr
