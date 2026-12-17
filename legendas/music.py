"""Música no áudio: onde há canto e onde há só instrumental.

Um classificador de áudio local marca janelas de 10 s (a cada 5 s) com a chance de fala, canto e música.
Aqui ficam as regras que transformam essas chances em trechos:

- `sung`: alguém canta (a letra será transcrita e vai entre ♪);
- `instrumental`: música sem fala e sem canto (vira um bloco ♪ sozinho, se não houver palavras por cima).

Fala por cima de música não entra em nenhum dos dois."""

import math
import os
import wave
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from legendas.chunks import Chunk
from legendas.config import MUSIC_MODEL_REPO
from legendas.fsio import read_json, write_json_atomic
from legendas.steps.base import StepError
from legendas.transcript import Word

MISSING_MUSIC_MODEL = "Modelo de música não encontrado. Rode: uv run python -m legendas download-music-model"
MISSING_MUSIC_PACKAGE = "O classificador de música não está instalado. Rode: uv sync --extra music"
SINGING_LABELS = ("Singing", "Male singing", "Female singing", "Choir")
NEEDED_LABELS = ("Speech", "Music", *SINGING_LABELS)
SAMPLE_RATE = 16000
BATCH = 8

WINDOW_S = 10.0
HOP_S = 5.0
SING_HIGH = 0.15  # chance de canto que basta para semear um trecho cantado
SING_LOW = 0.08  # chance mínima das janelas vizinhas que prolongam o trecho
MUSIC_MIN = 0.5
SPEECH_MAX = 0.5
MIN_INSTRUMENTAL_S = 8.0
WORD_PAD_S = 1.0  # folga em volta de cada palavra ao recortar o instrumental
SUNG_PAD_S = 1.0  # folga em volta de um trecho cantado, para não cortar a primeira nem a última palavra
MAX_CHUNK_S = 30.0  # a janela do Whisper
LANGUAGE_RATIO = 2.0  # o inglês precisa ser pelo menos 2x mais provável que o idioma do trabalho


@dataclass(frozen=True)
class MusicWindow:
    start: float
    speech: float
    singing: float
    music: float


@dataclass(frozen=True)
class MusicSpan:
    start: float
    end: float
    kind: str  # "sung" | "instrumental"


def _is_sung_candidate(w: MusicWindow, floor: float) -> bool:
    return w.singing >= floor and w.singing >= w.speech


def _adjacent(a: MusicWindow, b: MusicWindow) -> bool:
    return abs(b.start - a.start - HOP_S) < 1e-6


def _kinds(windows: list[MusicWindow]) -> list[str | None]:
    sung = [_is_sung_candidate(w, SING_HIGH) for w in windows]
    # o canto fraco ao lado de canto forte faz parte do mesmo trecho (primeiro para a frente, depois para trás)
    for i in range(1, len(windows)):
        if sung[i - 1] and not sung[i] and _adjacent(windows[i - 1], windows[i]):
            sung[i] = _is_sung_candidate(windows[i], SING_LOW)
    for i in range(len(windows) - 2, -1, -1):
        if sung[i + 1] and not sung[i] and _adjacent(windows[i], windows[i + 1]):
            sung[i] = _is_sung_candidate(windows[i], SING_LOW)
    kinds: list[str | None] = []
    for w, is_sung in zip(windows, sung):
        if is_sung:
            kinds.append("sung")
        elif w.music >= MUSIC_MIN and w.speech < SPEECH_MAX:
            kinds.append("instrumental")
        else:
            kinds.append(None)
    return kinds


def find_music_spans(windows: list[MusicWindow]) -> list[MusicSpan]:
    """Cada janela vale pelos seus 5 s do meio; janelas seguidas do mesmo tipo viram um trecho só."""
    windows = sorted(windows, key=lambda w: w.start)
    margin = (WINDOW_S - HOP_S) / 2
    spans: list[MusicSpan] = []
    previous: MusicWindow | None = None
    for window, kind in zip(windows, _kinds(windows)):
        if kind is None:
            previous = None
            continue
        start, end = window.start + margin, window.start + margin + HOP_S
        if previous is not None and spans and spans[-1].kind == kind and _adjacent(previous, window):
            spans[-1] = MusicSpan(spans[-1].start, end, kind)
        else:
            spans.append(MusicSpan(start, end, kind))
        previous = window
    return spans


def sung_spans(spans: list[MusicSpan]) -> list[MusicSpan]:
    return [s for s in spans if s.kind == "sung"]


def instrumental_pieces(
    spans: list[MusicSpan], words: list[Word], *, min_s: float = MIN_INSTRUMENTAL_S, pad: float = WORD_PAD_S
) -> list[MusicSpan]:
    """Os trechos instrumentais sem o que está perto de palavras (fala sobre música não leva ♪); só ficam os
    pedaços de pelo menos `min_s` segundos."""
    pieces: list[MusicSpan] = []
    for span in spans:
        if span.kind != "instrumental":
            continue
        cursor = span.start
        for word in sorted(words, key=lambda w: w.start):
            cut_start, cut_end = word.start - pad, word.end + pad
            if cut_end <= cursor or cut_start >= span.end:
                continue
            if cut_start - cursor >= min_s:
                pieces.append(MusicSpan(cursor, cut_start, "instrumental"))
            cursor = max(cursor, cut_end)
        if span.end - cursor >= min_s:
            pieces.append(MusicSpan(cursor, span.end, "instrumental"))
    return pieces


def music_model_path(models_dir: Path) -> Path:
    return models_dir / "music-model"


def windows_from_probabilities(
    starts: Sequence[float], probs: Sequence[Sequence[float]], labels: dict[str, int]
) -> list[MusicWindow]:
    """`labels` diz o número de cada classe do modelo; o canto é a maior chance entre as classes de canto."""
    missing = [name for name in NEEDED_LABELS if name not in labels]
    if missing:
        raise StepError(f"O modelo de música não tem a classe: {', '.join(missing)}.")
    return [
        MusicWindow(
            float(start),
            round(float(row[labels["Speech"]]), 3),
            round(max(float(row[labels[name]]) for name in SINGING_LABELS), 3),
            round(float(row[labels["Music"]]), 3),
        )
        for start, row in zip(starts, probs)
    ]


def tag_music(audio: Path, model_dir: Path, on_progress: Callable[[float], None] | None = None) -> list[MusicWindow]:
    """Classifica o áudio inteiro em janelas de 10 s a cada 5 s. Tudo local; só números saem daqui."""
    model_dir = Path(model_dir)
    if not model_dir.exists():
        raise StepError(MISSING_MUSIC_MODEL)
    os.environ["HF_HUB_OFFLINE"] = "1"
    try:
        import numpy as np
        import torch
        from transformers import ASTFeatureExtractor, ASTForAudioClassification
    except ImportError:
        raise StepError(MISSING_MUSIC_PACKAGE) from None
    with wave.open(str(audio)) as f:
        pcm = np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    extractor = ASTFeatureExtractor.from_pretrained(str(model_dir))
    model = ASTForAudioClassification.from_pretrained(str(model_dir), local_files_only=True).eval()
    labels = {name: int(index) for index, name in model.config.id2label.items()}
    total_s = len(pcm) / SAMPLE_RATE
    starts = [i * HOP_S for i in range(int(max(total_s - 1, 1) // HOP_S) + 1)]
    windows: list[MusicWindow] = []
    with torch.inference_mode():
        for first in range(0, len(starts), BATCH):
            batch = starts[first : first + BATCH]
            clips = [pcm[int(s * SAMPLE_RATE) : int((s + WINDOW_S) * SAMPLE_RATE)] for s in batch]
            inputs = extractor(clips, sampling_rate=SAMPLE_RATE, return_tensors="pt")
            probs = torch.sigmoid(model(**inputs).logits).numpy()
            windows.extend(windows_from_probabilities(batch, probs, labels))
            if on_progress:
                on_progress(len(windows) / len(starts))
    return windows


def default_tagger() -> Callable[[Path], list[MusicWindow]]:
    from legendas.config import load_settings

    model_dir = music_model_path(load_settings().models_dir)
    return lambda audio: tag_music(audio, model_dir)


def cached_music(job_dir: Path) -> list[MusicWindow] | None:
    """O que já foi classificado (musica.json), sem nunca rodar o classificador; `None` se não houver ou se o
    áudio for mais novo que o arquivo. Sem o áudio por perto, o arquivo vale."""
    audio, cache = job_dir / "audio.wav", job_dir / "musica.json"
    try:
        if audio.exists() and cache.stat().st_mtime < audio.stat().st_mtime:
            return None
        data = read_json(cache)
        if data["version"] == 1:
            return [MusicWindow(**w) for w in data["windows"]]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def load_music(job_dir: Path, tagger: Callable[[Path], list[MusicWindow]] | None = None) -> list[MusicWindow]:
    """Usa o musica.json se ele for mais novo que o áudio; senão classifica de novo e grava."""
    cached = cached_music(job_dir)
    if cached is not None:
        return cached
    windows = (tagger or default_tagger())(job_dir / "audio.wav")
    write_json_atomic(
        job_dir / "musica.json",
        {
            "version": 1,
            "windows": [
                {"start": w.start, "speech": w.speech, "singing": w.singing, "music": w.music} for w in windows
            ],
        },
    )
    return windows


def download_music_model(models_dir: Path) -> Path:
    """Único uso da internet deste módulo: baixa o classificador (uns 330 MB) uma vez."""
    from huggingface_hub import snapshot_download

    target = music_model_path(models_dir)
    snapshot_download(
        repo_id=MUSIC_MODEL_REPO,
        local_dir=target,
        allow_patterns=["config.json", "preprocessor_config.json", "model.safetensors"],
    )
    return target


def pick_sung_language(probs: dict[str, float], job_language: str, *, ratio: float = LANGUAGE_RATIO) -> str:
    """Idioma de um trecho cantado: o do trabalho, a menos que o inglês seja claramente mais provável.
    (A identificação de idioma do Whisper erra muito na fala deste tipo de áudio; por isso só vale aqui.)"""
    if job_language == "en":
        return "en"
    english = probs.get("en", 0.0)
    if english > 0.0 and english >= ratio * probs.get(job_language, 0.0):
        return "en"
    return job_language


def plan_sung_chunks(
    spans: list[MusicSpan], duration_s: float, *, max_len: float = MAX_CHUNK_S, pad: float = SUNG_PAD_S
) -> list[Chunk]:
    """Os pedaços de áudio a transcrever nos trechos cantados: cada trecho ganha uma folga, trechos que se
    encontram viram um só, e o que passa de `max_len` é dividido em partes iguais."""
    ranges: list[list[float]] = []
    for span in sorted(sung_spans(spans), key=lambda s: s.start):
        start, end = max(0.0, span.start - pad), min(duration_s, span.end + pad)
        if end <= start:
            continue
        if ranges and start <= ranges[-1][1]:
            ranges[-1][1] = max(ranges[-1][1], end)
        else:
            ranges.append([start, end])
    chunks: list[Chunk] = []
    for start, end in ranges:
        parts = max(1, math.ceil((end - start) / max_len - 1e-9))
        size = (end - start) / parts
        for k in range(parts):
            chunks.append(Chunk(len(chunks) + 1, round(start + k * size, 3), round(end if k == parts - 1 else start + (k + 1) * size, 3)))
    return chunks
