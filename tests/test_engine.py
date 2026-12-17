import inspect
import os
import sys
import types
from pathlib import Path

import pytest

from legendas.__main__ import main
from legendas.asr.engine import (
    MlxWhisperEngine,
    build_transcribe_kwargs,
    download_model,
    initial_prompt_for,
    model_path,
    words_from_result,
)
from legendas.config import MODEL_REPO
from legendas.steps.base import StepError
from legendas.transcript import Word


def test_prompts_use_variant_spelling():
    pt = initial_prompt_for("pt-PT")
    assert all(w in pt for w in ("receção", "espetador", "facto"))
    br = initial_prompt_for("pt-BR")
    assert all(w in br for w in ("recepção", "espectador", "fato"))
    assert initial_prompt_for("en") is None


def test_prompt_for_unknown_variant_raises():
    with pytest.raises(ValueError):
        initial_prompt_for("es")


def test_kwargs_exact():
    assert build_transcribe_kwargs(Path("/m"), "pt", None) == {
        "path_or_hf_repo": "/m",
        "language": "pt",
        "word_timestamps": True,
        "condition_on_previous_text": False,
        "verbose": None,
    }


def test_kwargs_include_prompt_when_given():
    assert build_transcribe_kwargs(Path("/m"), "pt", "Olá.")["initial_prompt"] == "Olá."


def test_words_from_result_strips_and_maps():
    result = {
        "segments": [
            {"words": [{"word": " Olá,", "start": 0.1, "end": 0.4, "probability": 0.9}]},
            {"words": [{"word": " mundo.", "start": 0.5, "end": 0.9}]},
            {"text": "segmento sem palavras"},
        ]
    }
    assert words_from_result(result) == [Word("Olá,", 0.1, 0.4, 0.9), Word("mundo.", 0.5, 0.9, None)]


def test_model_path(tmp_path):
    assert model_path(tmp_path) == tmp_path / "whisper-large-v3-turbo"


def test_engine_refuses_missing_model_and_stays_offline(tmp_path, monkeypatch):
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    with pytest.raises(StepError) as error:
        MlxWhisperEngine(tmp_path / "nao-existe")
    assert str(error.value) == "Modelo não encontrado. Rode: uv run python -m legendas download-model"
    assert os.environ["HF_HUB_OFFLINE"] == "1"


def test_engine_reports_missing_package(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "mlx_whisper", None)  # faz o import falhar
    engine = MlxWhisperEngine(tmp_path)
    with pytest.raises(StepError, match="mlx-whisper não está instalado"):
        engine.transcribe(tmp_path / "audio.wav", "pt", None)


def test_engine_calls_mlx_whisper_with_the_exact_kwargs(tmp_path, monkeypatch):
    calls = []

    def fake_transcribe(audio, **kwargs):
        calls.append((audio, kwargs))
        return {"segments": [{"words": [{"word": " sim", "start": 0.0, "end": 0.3, "probability": 0.8}]}]}

    monkeypatch.setitem(sys.modules, "mlx_whisper", types.SimpleNamespace(transcribe=fake_transcribe))
    words = MlxWhisperEngine(tmp_path).transcribe(tmp_path / "parte.wav", "pt", "Olá.")
    assert words == [Word("sim", 0.0, 0.3, 0.8)]
    assert calls == [(str(tmp_path / "parte.wav"), build_transcribe_kwargs(tmp_path, "pt", "Olá."))]


def test_download_model_calls_snapshot_download(tmp_path, monkeypatch):
    hub = pytest.importorskip("huggingface_hub")
    calls = []
    monkeypatch.setattr(hub, "snapshot_download", lambda **kwargs: calls.append(kwargs))
    assert download_model(tmp_path) == tmp_path / "whisper-large-v3-turbo"
    assert calls == [{"repo_id": MODEL_REPO, "local_dir": tmp_path / "whisper-large-v3-turbo"}]


def test_cli_download_model_prints_the_path(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LEGENDAS_ROOT", str(tmp_path))
    seen = []
    monkeypatch.setattr("legendas.asr.engine.download_model", lambda models_dir: seen.append(models_dir) or models_dir / "m")
    assert main(["download-model"]) == 0
    assert seen == [tmp_path / "models"] and str(tmp_path / "models" / "m") in capsys.readouterr().out


def test_cli_download_model_without_the_package(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LEGENDAS_ROOT", str(tmp_path))

    def missing(models_dir):
        raise ImportError("huggingface_hub")

    monkeypatch.setattr("legendas.asr.engine.download_model", missing)
    assert main(["download-model"]) == 1
    assert "uv sync --extra asr" in capsys.readouterr().err


def test_kwargs_exist_in_mlx_signature():
    mlx_whisper = pytest.importorskip("mlx_whisper")
    params = inspect.signature(mlx_whisper.transcribe).parameters
    assert {"path_or_hf_repo", "word_timestamps", "condition_on_previous_text", "initial_prompt", "verbose"} <= set(params)


def test_language_probabilities_are_normalised_over_the_asked_languages(tmp_path, monkeypatch):
    engine = MlxWhisperEngine(tmp_path)
    monkeypatch.setattr(engine, "_detect_all_languages", lambda audio: {"pt": 0.1, "en": 0.3, "de": 0.6})
    assert engine.language_probabilities(tmp_path / "a.wav", ("pt", "en")) == pytest.approx({"pt": 0.25, "en": 0.75})


def test_language_probabilities_with_no_mass_split_evenly(tmp_path, monkeypatch):
    engine = MlxWhisperEngine(tmp_path)
    monkeypatch.setattr(engine, "_detect_all_languages", lambda audio: {"de": 1.0})
    assert engine.language_probabilities(tmp_path / "a.wav", ("pt", "en")) == {"pt": 0.5, "en": 0.5}


def test_language_detection_hooks_exist_in_mlx():
    pytest.importorskip("mlx_whisper")
    from mlx_whisper import audio
    from mlx_whisper.transcribe import ModelHolder
    from mlx_whisper.whisper import Whisper

    assert {"log_mel_spectrogram", "pad_or_trim", "load_audio", "N_FRAMES", "N_SAMPLES"} <= set(dir(audio))
    assert hasattr(ModelHolder, "get_model") and hasattr(Whisper, "detect_language")
