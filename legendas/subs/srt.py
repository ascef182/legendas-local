"""Ler e escrever .srt, e converter para WebVTT (o formato que o navegador entende)."""

import re
from dataclasses import dataclass, field
from pathlib import Path

_TIMECODE = re.compile(r"^(\d+):(\d{2}):(\d{2})[,.](\d{1,3})$")
_BLANK_RUN = re.compile(r"\n{2,}")


@dataclass
class Cue:
    index: int
    start: float
    end: float
    lines: list[str]
    flags: list[str] = field(default_factory=list)


def format_timecode(seconds: float) -> str:
    total_ms = max(0, round(seconds * 1000))  # arredonda em milissegundos antes de dividir
    hours, rest = divmod(total_ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, ms = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def parse_timecode(text: str) -> float:
    match = _TIMECODE.match(text.strip())
    if not match:
        raise ValueError(f"Tempo inválido: {text!r}")
    hours, minutes, secs, ms = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + int(secs) + int(ms.ljust(3, "0")) / 1000


def write_srt(cues: list[Cue], path: Path) -> None:
    blocks = []
    for number, cue in enumerate(cues, start=1):
        times = f"{format_timecode(cue.start)} --> {format_timecode(cue.end)}"
        blocks.append(f"{number}\n{times}\n" + "\n".join(cue.lines) + "\n\n")
    # CRLF, como um .srt de referência (o Subtitle Edit no Windows grava assim)
    Path(path).write_text("".join(blocks), encoding="utf-8", newline="\r\n")


def parse_srt(text: str) -> list[Cue]:
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if not text:
        return []
    cues = []
    for position, block in enumerate(_BLANK_RUN.split(text), start=1):
        lines = block.split("\n")
        if "-->" not in lines[0] and len(lines) > 1:
            number_line, lines = lines[0], lines[1:]
            index = int(number_line.strip()) if number_line.strip().isdigit() else position
        else:
            index = position
        if "-->" not in lines[0]:
            raise ValueError(f"A legenda {position} não tem a linha de tempo: {block[:40]!r}")
        start_text, _, rest = lines[0].partition("-->")
        end_text = rest.split()[0] if rest.split() else ""
        cues.append(Cue(index, parse_timecode(start_text), parse_timecode(end_text), lines[1:]))
    return cues


def srt_to_vtt(text: str) -> str:
    blocks = []
    for cue in parse_srt(text):
        times = f"{format_timecode(cue.start)} --> {format_timecode(cue.end)}".replace(",", ".")
        blocks.append(f"{times}\n" + "\n".join(cue.lines) + "\n\n")
    return "WEBVTT\n\n" + "".join(blocks)
