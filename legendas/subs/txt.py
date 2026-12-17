"""O TXT de legendas: os mesmos blocos do .srt, mas sem número nem timecode.

Formato de um .srt de referência: UTF-8 sem BOM e quebras de linha CRLF; uma linha em branco entre os blocos."""

from pathlib import Path

from legendas.subs.srt import Cue


def write_txt(cues: list[Cue], path: Path) -> None:
    blocks = ["\n".join(cue.lines) + "\n\n" for cue in cues]
    Path(path).write_text("".join(blocks), encoding="utf-8", newline="\r\n")


def parse_txt(text: str) -> list[list[str]]:
    """Lê os blocos (listas de linhas). Aceita CRLF, LF e CR, BOM, linhas em branco a mais e espaços no fim."""
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in text.split("\n"):
        if line.strip():
            current.append(line.rstrip())
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    return blocks
