"""A onda do áudio: uma altura (0 a 1) a cada 0,1 s, calculada pelo ffmpeg e guardada em ondas.json."""

import re
from collections.abc import Callable
from pathlib import Path

from legendas.fsio import read_json, write_json_atomic
from legendas.media import run_capture

STEP_S = 0.1
_PEAK = re.compile(r"lavfi\.astats\.Overall\.Peak_level=(-?inf|-?\d+(?:\.\d+)?)")


def build_peaks_command(audio: Path) -> list[str]:
    """Uma janela de 1600 amostras = 0,1 s, para o áudio de 16 kHz que a etapa 1 produz."""
    return [
        "ffmpeg", "-hide_banner", "-nostdin", "-i", str(audio),
        "-af", "asetnsamples=n=1600:p=0,astats=metadata=1:reset=1,ametadata=print:key=lavfi.astats.Overall.Peak_level:file=-",
        "-f", "null", "-",
    ]


def parse_peaks(text: str) -> list[float]:
    peaks = []
    for value in _PEAK.findall(text):
        peaks.append(0.0 if "inf" in value else min(1.0, 10 ** (float(value) / 20)))
    return peaks


def load_peaks(job_dir: Path, run_cmd: Callable[[list[str]], str] = run_capture) -> list[float]:
    """Usa o ondas.json se ele for mais novo que o áudio; senão calcula de novo e grava."""
    audio, cache = job_dir / "audio.wav", job_dir / "ondas.json"
    if cache.exists() and cache.stat().st_mtime >= audio.stat().st_mtime:
        try:
            data = read_json(cache)
            if data["step_s"] == STEP_S:
                return [float(p) for p in data["peaks"]]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    peaks = [round(p, 3) for p in parse_peaks(run_cmd(build_peaks_command(audio)))]  # igual ao que o cache devolve
    write_json_atomic(cache, {"step_s": STEP_S, "peaks": peaks})
    return peaks
