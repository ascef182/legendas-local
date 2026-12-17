"""Abrir arquivos do trabalho no Mac: o .srt no Subtitle Edit e o .txt no programa padrão."""

import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class OpenResult:
    ok: bool
    message: str


def _show_in_finder(path: Path | str, run: Callable) -> None:
    run(["open", "-R", str(path)], capture_output=True)


def open_in_subtitle_edit(path: Path | str, run: Callable = subprocess.run) -> OpenResult:
    if run(["open", "-a", "Subtitle Edit", str(path)], capture_output=True).returncode == 0:
        return OpenResult(True, "")
    _show_in_finder(path, run)
    return OpenResult(False, "Subtitle Edit não encontrado; mostrei o arquivo no Finder.")


def open_file(path: Path | str, run: Callable = subprocess.run) -> OpenResult:
    if run(["open", str(path)], capture_output=True).returncode == 0:
        return OpenResult(True, "")
    _show_in_finder(path, run)
    return OpenResult(False, "Não consegui abrir o arquivo; mostrei no Finder.")
