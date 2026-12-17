import os
from pathlib import Path

import pytest

from legendas.config import Settings
from legendas.jobs import JobStore


@pytest.fixture(autouse=True)
def music_off_by_default(monkeypatch):
    """Os testes não carregam o classificador de música de verdade; os que precisam dele ligam `use_music`."""
    monkeypatch.setenv("LEGENDAS_MUSIC", "0")


@pytest.fixture
def settings(tmp_path):
    return Settings(root=tmp_path)


@pytest.fixture
def store(settings):
    return JobStore(settings.jobs_dir)


@pytest.fixture
def real_film():
    """Caminho do filme real (só para testes marcados com `film`). Pula se o original já foi para a Lixeira."""
    path = Path(os.environ.get("LEGENDAS_TEST_FILM", ""))
    if not path.is_file():
        pytest.skip(f"o filme não está em {path} (talvez já esteja na Lixeira)")
    return path


@pytest.fixture
def real_audio():
    """Áudio real: de LEGENDAS_TEST_AUDIO (um audio.wav já extraído) ou, se não houver, do filme real."""
    path = Path(os.environ.get("LEGENDAS_TEST_AUDIO") or os.environ.get("LEGENDAS_TEST_FILM", ""))
    if not path.is_file():
        pytest.skip("defina LEGENDAS_TEST_AUDIO com um audio.wav já extraído (o filme original pode ter ido para a Lixeira)")
    return path


class FakeRunner:
    """Grava as chamadas; `error` faz o próximo start levantar essa exceção."""

    def __init__(self):
        self.calls = []
        self.cancels = []
        self.reconciled = 0
        self.error = None

    def start(self, job_id, step):
        if self.error:
            raise self.error
        self.calls.append((job_id, step))
        return 1234

    def cancel(self, job_id, step):
        self.cancels.append((job_id, step))

    def reconcile(self):
        self.reconciled += 1


@pytest.fixture
def root(settings):
    return settings.root


@pytest.fixture
def runner():
    return FakeRunner()


@pytest.fixture
def client(settings, runner, registry):
    from fastapi.testclient import TestClient

    from legendas.web.app import create_app

    return TestClient(create_app(settings, runner))


@pytest.fixture
def registry(monkeypatch):
    """Registro de etapas vazio, para os testes não vazarem etapas uns para os outros."""
    from legendas.steps import base

    monkeypatch.setattr(base, "_REGISTRY", {})
    return base


def pytest_collection_modifyitems(config, items):
    if os.environ.get("LEGENDAS_TEST_FILM") or os.environ.get("LEGENDAS_TEST_AUDIO"):
        return
    skip_film = pytest.mark.skip(reason="defina LEGENDAS_TEST_FILM (ou LEGENDAS_TEST_AUDIO) para rodar testes com mídia real")
    for item in items:
        if "film" in item.keywords:
            item.add_marker(skip_film)
