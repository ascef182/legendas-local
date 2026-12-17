"""Adaptador do modelo de transcrição (Whisper via MLX), sempre local.

Nada neste módulo importa `mlx_whisper` ou `huggingface_hub` no topo: só quem de fato transcreve (ou baixa o
modelo) paga o custo. `download_model` é o ÚNICO lugar do projeto que usa a internet."""

import os
from pathlib import Path
from collections.abc import Sequence
from typing import Protocol

from legendas.config import MODEL_REPO
from legendas.steps.base import StepError
from legendas.transcript import Word

MISSING_MODEL = "Modelo não encontrado. Rode: uv run python -m legendas download-model"

# Frases curtas na ortografia de cada variante: só servem para orientar o modelo na hora de escrever.
_PROMPTS = {
    "pt-PT": "Olá, bom dia. Estás bem? O espetador viu o facto e a receção foi ótima.",
    "pt-BR": "Oi, bom dia. Você está bem? O espectador viu o fato e a recepção foi ótima.",
    "en": None,
}


class Engine(Protocol):
    def transcribe(self, audio_path: Path, language: str, prompt: str | None) -> list[Word]:
        """Transcreve o áudio dado; os tempos são relativos ao início desse áudio."""

    def language_probabilities(self, audio_path: Path, languages: Sequence[str]) -> dict[str, float]:
        """Chance de cada idioma pedido (somando 1) para os primeiros 30 s do áudio dado."""


def initial_prompt_for(variant: str) -> str | None:
    if variant not in _PROMPTS:
        raise ValueError(f"Variante desconhecida: {variant}")
    return _PROMPTS[variant]


def model_path(models_dir: Path) -> Path:
    return models_dir / "whisper-large-v3-turbo"


def build_transcribe_kwargs(model_dir: Path, language: str, prompt: str | None) -> dict:
    kwargs: dict = {
        "path_or_hf_repo": str(model_dir),
        "language": language,
        "word_timestamps": True,
        "condition_on_previous_text": False,  # um erro de uma frase não pode contaminar as seguintes
        "verbose": None,
    }
    if prompt is not None:
        kwargs["initial_prompt"] = prompt
    return kwargs


def words_from_result(result: dict) -> list[Word]:
    words = []
    for segment in result.get("segments", []):
        for item in segment.get("words", []):
            words.append(Word(item["word"].strip(), item["start"], item["end"], item.get("probability")))
    return words


class MlxWhisperEngine:
    def __init__(self, model_dir: Path):
        # Antes de qualquer import: com isto o huggingface_hub nunca tenta falar com a internet.
        os.environ["HF_HUB_OFFLINE"] = "1"
        if not Path(model_dir).exists():
            raise StepError(MISSING_MODEL)
        self.model_dir = Path(model_dir)

    def transcribe(self, audio_path: Path, language: str, prompt: str | None) -> list[Word]:
        try:
            import mlx_whisper
        except ImportError:
            raise StepError("O pacote mlx-whisper não está instalado. Rode: uv sync --extra asr") from None
        result = mlx_whisper.transcribe(str(audio_path), **build_transcribe_kwargs(self.model_dir, language, prompt))
        return words_from_result(result)

    def _detect_all_languages(self, audio_path: Path) -> dict[str, float]:
        """Chance de cada idioma que o Whisper conhece, pelos primeiros 30 s do áudio."""
        try:
            import mlx.core as mx
            from mlx_whisper.audio import N_FRAMES, N_SAMPLES, load_audio, log_mel_spectrogram, pad_or_trim
            from mlx_whisper.transcribe import ModelHolder
        except ImportError:
            raise StepError("O pacote mlx-whisper não está instalado. Rode: uv sync --extra asr") from None
        model = ModelHolder.get_model(str(self.model_dir), mx.float16)  # o mesmo modelo que já está na memória
        mel = log_mel_spectrogram(load_audio(str(audio_path)), n_mels=model.dims.n_mels, padding=N_SAMPLES)
        _, probs = model.detect_language(pad_or_trim(mel, N_FRAMES, axis=-2).astype(mx.float16))
        return dict(probs)

    def language_probabilities(self, audio_path: Path, languages: Sequence[str]) -> dict[str, float]:
        return _normalise(self._detect_all_languages(audio_path), languages)


def _normalise(probs: dict[str, float], languages: Sequence[str]) -> dict[str, float]:
    chosen = {code: float(probs.get(code, 0.0)) for code in languages}
    total = sum(chosen.values())
    if total <= 0.0:
        return {code: 1.0 / len(chosen) for code in chosen}
    return {code: value / total for code, value in chosen.items()}


def download_model(models_dir: Path) -> Path:
    from huggingface_hub import snapshot_download

    target = model_path(models_dir)
    snapshot_download(repo_id=MODEL_REPO, local_dir=target)
    return target
