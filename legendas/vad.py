"""Detector de fala (Silero VAD): só a fala vai para o Whisper.

Música, sons da cidade e aplausos não são fala; se o Whisper os vê, ele inventa texto (uma frase repetida a
cada 30 s, por exemplo). Aqui achamos os trechos de fala e os agrupamos em pedaços de até 30 s."""

import wave
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from legendas.chunks import Chunk
from legendas.fsio import read_json, write_json_atomic
from legendas.steps.base import StepError

SAMPLE_RATE = 16000
MAX_CHUNK_S = 30.0  # a janela do Whisper
MERGE_GAP_S = 1.5  # fala separada por menos que isto vai no mesmo pedaço
PAD_S = 0.3  # folga em volta de cada pedaço, para não cortar o começo nem o fim das palavras


@dataclass(frozen=True)
class SpeechSegment:
    start: float
    end: float


def _read_wav(path: Path):
    import numpy as np
    import torch

    with wave.open(str(path)) as f:
        if f.getframerate() != SAMPLE_RATE or f.getnchannels() != 1 or f.getsampwidth() != 2:
            raise StepError("O áudio precisa ser 16 kHz, mono, 16 bits. Rode a etapa 1 de novo.")
        pcm = np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16)
    return torch.from_numpy(pcm.astype(np.float32) / 32768.0)


def detect_speech(audio: Path) -> list[SpeechSegment]:
    try:
        from silero_vad import get_speech_timestamps, load_silero_vad
    except ImportError:
        raise StepError("O detector de fala não está instalado. Rode: uv sync --extra vad") from None
    raw = get_speech_timestamps(
        _read_wav(audio),
        load_silero_vad(),
        sampling_rate=SAMPLE_RATE,
        return_seconds=True,
        min_speech_duration_ms=250,
        min_silence_duration_ms=300,
        speech_pad_ms=100,
        max_speech_duration_s=30,  # o próprio detector corta fala longa no melhor silêncio
    )
    return [SpeechSegment(float(s["start"]), float(s["end"])) for s in raw]


def load_speech(job_dir: Path, detector: Callable[[Path], list[SpeechSegment]] = detect_speech) -> list[SpeechSegment]:
    """Usa o fala.json se ele for mais novo que o áudio; senão detecta de novo e grava."""
    audio, cache = job_dir / "audio.wav", job_dir / "fala.json"
    if cache.exists() and cache.stat().st_mtime >= audio.stat().st_mtime:
        try:
            data = read_json(cache)
            if data["version"] == 1:
                return [SpeechSegment(float(s["start"]), float(s["end"])) for s in data["segments"]]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    segments = detector(audio)
    write_json_atomic(
        cache, {"version": 1, "segments": [{"start": s.start, "end": s.end} for s in segments]}
    )
    return segments


def plan_speech_chunks(
    segments: list[SpeechSegment],
    duration_s: float,
    max_len: float = MAX_CHUNK_S,
    merge_gap: float = MERGE_GAP_S,
    pad: float = PAD_S,
) -> list[Chunk]:
    """Junta fala próxima em pedaços de até `max_len` s (um trecho de fala maior que isso fica sozinho)."""
    groups: list[list[float]] = []
    for segment in sorted(segments, key=lambda s: (s.start, s.end)):
        if groups and segment.start - groups[-1][1] <= merge_gap and segment.end - groups[-1][0] <= max_len:
            groups[-1][1] = max(groups[-1][1], segment.end)
        else:
            groups.append([segment.start, segment.end])
    padded = [[max(0.0, start - pad), min(duration_s, end + pad)] for start, end in groups]
    for k in range(1, len(padded)):
        if padded[k][0] < padded[k - 1][1]:  # as folgas se encontraram: divide no meio
            middle = (padded[k][0] + padded[k - 1][1]) / 2
            padded[k][0] = padded[k - 1][1] = middle
    return [Chunk(i, round(start, 3), round(end, 3)) for i, (start, end) in enumerate(padded, start=1)]
