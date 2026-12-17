from pathlib import Path

import legendas
from legendas import config
from legendas.config import load_settings


def test_default_root_is_project_folder(monkeypatch):
    monkeypatch.delenv("LEGENDAS_ROOT", raising=False)
    assert load_settings().root == Path(legendas.__file__).resolve().parent.parent


def test_env_overrides_root(monkeypatch, tmp_path):
    monkeypatch.setenv("LEGENDAS_ROOT", str(tmp_path))
    s = load_settings()
    assert s.jobs_dir == tmp_path / "trabalhos" and s.models_dir == tmp_path / "models"


def test_server_host_is_loopback():
    assert config.HOST == "127.0.0.1"
