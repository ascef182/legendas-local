"""Ajustar os tempos das legendas ao perfil e conferir as regras duras."""

from dataclasses import dataclass

from legendas.subs.profiles import StyleProfile
from legendas.subs.srt import Cue

MIN_CUE_S = 0.2  # a menor duração aceitável ao encurtar uma legenda para abrir o intervalo mínimo
EPSILON = 1e-9


@dataclass(frozen=True)
class Violation:
    index: int
    rule: str
    detail: str


def _flag(cue: Cue, flag: str) -> None:
    if flag not in cue.flags:
        cue.flags.append(flag)


def fix_timing(cues: list[Cue], profile: StyleProfile, fps: float) -> list[Cue]:
    """Devolve legendas novas (a entrada não muda): em ordem, sem sobreposição, com o intervalo mínimo
    entre elas e a duração mínima sempre que houver espaço. Marca "short" e "cps" quando não dá para consertar."""
    gap = profile.min_gap(fps)
    fixed = []
    for cue in cues:
        start, end = (cue.start, cue.end) if cue.end >= cue.start else (cue.end, cue.start)
        fixed.append(Cue(cue.index, start, end, list(cue.lines), list(cue.flags)))
    fixed.sort(key=lambda c: (c.start, c.end))

    # 1. sem sobreposição e com o intervalo mínimo: encurta a anterior; se não sobrar nada dela, empurra a seguinte
    for k in range(1, len(fixed)):
        previous, current = fixed[k - 1], fixed[k]
        limit = current.start - gap
        if previous.end > limit:
            if limit - previous.start >= MIN_CUE_S:
                previous.end = limit
            else:
                current.start = previous.end + gap
        if current.end <= current.start:
            current.end = current.start + MIN_CUE_S

    # 2. duração mínima: estica o fim até onde der, sem invadir a próxima legenda
    for k, cue in enumerate(fixed):
        limit = fixed[k + 1].start - gap if k + 1 < len(fixed) else float("inf")
        wanted = cue.start + min(profile.min_duration, profile.max_duration)
        if cue.end < wanted:
            cue.end = max(cue.end, min(wanted, limit))
        if cue.end - cue.start < profile.min_duration - EPSILON:
            _flag(cue, "short")
        characters = sum(len(line) for line in cue.lines)
        if characters / (cue.end - cue.start) > profile.max_cps + EPSILON:
            _flag(cue, "cps")

    for number, cue in enumerate(fixed, start=1):
        cue.index = number
    return fixed


def check_hard_rules(cues: list[Cue], profile: StyleProfile) -> list[Violation]:
    """Regras que nenhuma legenda pode quebrar. "short", "cps" e intervalo curto são macias e ficam de fora."""
    violations: list[Violation] = []
    for k, cue in enumerate(cues):
        if len(cue.lines) > profile.max_lines:
            violations.append(Violation(cue.index, "lines", f"{len(cue.lines)} linhas (máximo {profile.max_lines})"))
        if "too_long" not in cue.flags:
            for line in cue.lines:
                if len(line) > profile.max_chars_per_line:
                    detail = f"linha com {len(line)} caracteres (máximo {profile.max_chars_per_line})"
                    violations.append(Violation(cue.index, "chars", detail))
                    break
        if cue.end - cue.start > profile.max_duration + EPSILON:
            violations.append(Violation(cue.index, "duration", f"dura {cue.end - cue.start:.2f} s (máximo {profile.max_duration:g} s)"))
        if cue.end <= cue.start:
            violations.append(Violation(cue.index, "order", "o fim não vem depois do início"))
        if k > 0:
            previous = cues[k - 1]
            if cue.start < previous.start:
                violations.append(Violation(cue.index, "order", "fora de ordem: começa antes da legenda anterior"))
            elif cue.start < previous.end - EPSILON:
                violations.append(Violation(cue.index, "overlap", "começa antes de a legenda anterior terminar"))
    return violations
