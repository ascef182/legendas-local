"""Cortar o áudio em partes nos silêncios, para o modelo nunca ver um filme inteiro de uma vez."""

import re
from dataclasses import dataclass
from pathlib import Path

from legendas.config import CHUNK_MAX_S, CHUNK_MIN_S, CHUNK_TARGET_S

MIN_TAIL_S = 30.0  # um resto menor que isto é absorvido pela parte anterior

_START = re.compile(r"silence_start:\s*(-?\d+(?:\.\d+)?)")
_END = re.compile(r"silence_end:\s*(-?\d+(?:\.\d+)?)")


@dataclass(frozen=True)
class Silence:
    start: float
    end: float


@dataclass(frozen=True)
class Chunk:
    index: int  # a partir de 1
    start: float
    end: float


def build_silencedetect_command(audio: Path) -> list[str]:
    return [
        "ffmpeg", "-hide_banner", "-nostdin", "-i", str(audio),
        "-af", "silencedetect=noise=-35dB:d=0.5", "-f", "null", "-",
    ]


def parse_silencedetect(stderr: str, duration_s: float) -> list[Silence]:
    """Lê a saída do filtro `silencedetect`. Um silêncio que não termina vai até o fim do áudio."""
    silences: list[Silence] = []
    open_start: float | None = None
    for line in stderr.splitlines():
        start_match, end_match = _START.search(line), _END.search(line)
        if start_match:
            open_start = min(max(float(start_match.group(1)), 0.0), duration_s)
        elif end_match:
            end = min(max(float(end_match.group(1)), 0.0), duration_s)
            silences.append(Silence(open_start if open_start is not None else 0.0, end))
            open_start = None
    if open_start is not None:
        silences.append(Silence(open_start, duration_s))
    return silences


def plan_chunks(
    duration_s: float,
    silences: list[Silence],
    target: float = CHUNK_TARGET_S,
    min_len: float = CHUNK_MIN_S,
    max_len: float = CHUNK_MAX_S,
) -> list[Chunk]:
    """Partes de cerca de `target` segundos, cortadas no meio do silêncio mais próximo do alvo
    (dentro de `min_len`..`max_len`); sem silêncio na janela, corta no alvo."""
    midpoints = sorted((s.start + s.end) / 2 for s in silences)
    chunks: list[Chunk] = []
    start = 0.0
    while start < duration_s:
        window = [m for m in midpoints if start + min_len <= m <= start + max_len and m < duration_s]
        cut = min(window, key=lambda m: abs(m - (start + target))) if window else start + target
        if cut >= duration_s or duration_s - cut < MIN_TAIL_S:
            cut = duration_s
        chunks.append(Chunk(len(chunks) + 1, start, cut))
        start = cut
    return chunks
