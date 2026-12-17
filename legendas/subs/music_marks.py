"""Pôr o ♪ nas legendas: letra cantada vai entre ♪, música sem letra vira um bloco ♪ sozinho.

Uma legenda nunca mistura palavras cantadas e faladas: o texto é dividido nessas duas espécies antes de montar
os blocos. Nas cantadas, as linhas são montadas com 2 caracteres a menos, para o ♪ caber nos 42."""

from dataclasses import replace

from legendas.chunks import Chunk
from legendas.music import MusicSpan
from legendas.subs.linebreak import break_lines
from legendas.subs.profiles import StyleProfile
from legendas.subs.segment import build_cues
from legendas.subs.srt import Cue
from legendas.transcript import Word

NOTE = "♪"
NOTE_MARGIN = 2  # "♪ " no começo da primeira linha ou " ♪" no fim da última


def _is_sung(ranges: list[Chunk], word: Word) -> bool:
    middle = (word.start + word.end) / 2
    return any(r.start <= middle < r.end for r in ranges)


def _runs(words: list[Word], sung_ranges: list[Chunk]) -> list[tuple[bool, list[Word]]]:
    runs: list[tuple[bool, list[Word]]] = []
    for word in words:
        sung = _is_sung(sung_ranges, word)
        if runs and runs[-1][0] == sung:
            runs[-1][1].append(word)
        else:
            runs.append((sung, [word]))
    return runs


def _wrap(cue: Cue, profile: StyleProfile, lang: str) -> Cue:
    limit = profile.max_chars_per_line
    lines = list(cue.lines)
    lines[0] = f"{NOTE} {lines[0]}"
    lines[-1] = f"{lines[-1]} {NOTE}"
    flags = list(cue.flags)
    if any(len(line) > limit for line in lines):  # só acontece numa linha única de 39 a 40 caracteres
        rebroken = break_lines(" ".join(lines), limit, lang)
        if rebroken is not None:
            lines = rebroken
        elif "too_long" not in flags:
            flags.append("too_long")
    return replace(cue, lines=lines, flags=flags)


def _lone_note(piece: MusicSpan, profile: StyleProfile) -> Cue:
    flags: list[str] = []
    end = piece.end
    if end - piece.start > profile.max_duration:
        end, flags = piece.start + profile.max_duration, ["duration_clamped"]
    return Cue(0, piece.start, end, [NOTE], flags)


def build_marked_cues(
    words: list[Word], sung_ranges: list[Chunk], instrumental: list[MusicSpan], profile: StyleProfile, lang: str
) -> list[Cue]:
    narrow = replace(profile, max_chars_per_line=profile.max_chars_per_line - NOTE_MARGIN)
    cues: list[Cue] = []
    for sung, run in _runs(words, sung_ranges):
        if sung:
            cues.extend(_wrap(cue, profile, lang) for cue in build_cues(run, narrow, lang))
        else:
            cues.extend(build_cues(run, profile, lang))
    cues.extend(_lone_note(piece, profile) for piece in instrumental)
    cues.sort(key=lambda c: (c.start, c.end))
    return [replace(cue, index=number) for number, cue in enumerate(cues, start=1)]
