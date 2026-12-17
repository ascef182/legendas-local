"""Transcrição com tempo: cada palavra com início e fim. É o arquivo central entre as etapas."""

from dataclasses import dataclass, field, replace
from pathlib import Path

from legendas.fsio import read_json, write_json_atomic

VERSION = 1
MIN_WORD_S = 0.02  # duração mínima de uma palavra, e distância mínima entre os inícios de duas palavras


@dataclass(frozen=True)
class Word:
    text: str
    start: float
    end: float
    prob: float | None = None


@dataclass(frozen=True)
class Flag:
    """Trecho marcado para revisão. `kind`: repetition | fast_speech | long_word."""

    kind: str
    start: float
    end: float
    part: int | None
    detail: str


@dataclass
class Transcript:
    language: str
    variant: str
    duration_s: float
    words: list[Word] = field(default_factory=list)
    flags: list[Flag] = field(default_factory=list)


@dataclass
class PartResult:
    """Resultado de uma parte do áudio, com tempos já absolutos (contados desde o início do filme)."""

    index: int
    start: float
    end: float
    words: list[Word]
    flags: list[Flag]


def word_to_dict(word: Word) -> dict:
    return {"text": word.text, "start": word.start, "end": word.end, "prob": word.prob}


def flag_to_dict(flag: Flag) -> dict:
    return {"kind": flag.kind, "start": flag.start, "end": flag.end, "part": flag.part, "detail": flag.detail}


def sanitize_words(words: list[Word]) -> list[Word]:
    """Conserta tempos impossíveis vindos do modelo: início negativo, fim antes do início,
    palavras sobrepostas ou com o mesmo início. Palavras já corretas não mudam."""
    out: list[Word] = []
    for word in words:
        text = word.text.strip()
        if not text:
            continue
        start, end = max(word.start, 0.0), word.end
        if out:
            previous = out[-1]
            start = max(start, previous.start + MIN_WORD_S)
            if start < previous.end:
                out[-1] = replace(previous, end=start)
        if end <= start:
            end = start + MIN_WORD_S
        out.append(Word(text, start, end, word.prob))
    return out


def offset_words(words: list[Word], offset: float) -> list[Word]:
    return [replace(w, start=w.start + offset, end=w.end + offset) for w in words]


def merge_parts(parts: list[PartResult]) -> tuple[list[Word], list[Flag]]:
    words: list[Word] = []
    flags: list[Flag] = []
    for part in sorted(parts, key=lambda p: p.index):
        words.extend(part.words)
        flags.extend(part.flags)
    return words, flags


def save_transcript(transcript: Transcript, path: Path) -> None:
    write_json_atomic(
        path,
        {
            "version": VERSION,
            "language": transcript.language,
            "variant": transcript.variant,
            "duration_s": transcript.duration_s,
            "words": [word_to_dict(w) for w in transcript.words],
            "flags": [flag_to_dict(f) for f in transcript.flags],
        },
    )


def load_transcript(path: Path) -> Transcript:
    data = read_json(path)
    if data.get("version") != VERSION:
        raise ValueError(f"Este arquivo de transcrição tem uma versão não suportada: {data.get('version')}")
    return Transcript(
        language=data["language"],
        variant=data["variant"],
        duration_s=data["duration_s"],
        words=[Word(**w) for w in data["words"]],
        flags=[Flag(**f) for f in data["flags"]],
    )
