"""Configuração e constantes do projeto."""

import os
from dataclasses import dataclass
from pathlib import Path

HOST = "127.0.0.1"
PORT = 8765
MIN_FREE_BYTES = 5 * 1024**3
CHUNK_TARGET_S = 300.0
CHUNK_MIN_S = 180.0
CHUNK_MAX_S = 360.0
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".m4v"}
MODEL_REPO = "mlx-community/whisper-large-v3-turbo"
MUSIC_MODEL_REPO = "MIT/ast-finetuned-audioset-10-10-0.4593"


@dataclass(frozen=True)
class Settings:
    root: Path

    @property
    def jobs_dir(self) -> Path:
        return self.root / "trabalhos"

    @property
    def models_dir(self) -> Path:
        return self.root / "models"


def load_settings() -> Settings:
    env_root = os.environ.get("LEGENDAS_ROOT")
    root = Path(env_root) if env_root else Path(__file__).resolve().parent.parent
    return Settings(root=root)
