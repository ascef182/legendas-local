"""Medir o acerto da transcrição contra uma referência escrita à mão (taxa de erro de palavras, WER)."""

import re

from legendas.transcript import Transcript

MAX_CELLS = 25_000_000  # trechos de uns 10 minutos; o cálculo é palavra × palavra

_TOKEN = re.compile(r"\w+(?:[-']\w+)*")


def normalize(text: str) -> list[str]:
    """Minúsculas, sem pontuação, mantendo acentos; hífen e apóstrofo no meio da palavra ficam."""
    return _TOKEN.findall(text.lower().replace("’", "'"))


def word_error_rate(reference: str, hypothesis: str) -> float:
    """(substituições + inserções + remoções) ÷ palavras da referência. Pode passar de 1.0."""
    ref, hyp = normalize(reference), normalize(hypothesis)
    if not ref:
        raise ValueError("A referência não tem palavras.")
    if len(ref) * len(hyp) > MAX_CELLS:
        raise ValueError("Trecho grande demais para comparar: use um trecho de uns 10 minutos.")
    previous = list(range(len(hyp) + 1))
    for i, ref_word in enumerate(ref, start=1):
        current = [i]
        for j, hyp_word in enumerate(hyp, start=1):
            cost = 0 if ref_word == hyp_word else 1
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost))
        previous = current
    return previous[-1] / len(ref)


def transcript_text_between(transcript: Transcript, start: float, end: float) -> str:
    return " ".join(w.text for w in transcript.words if start <= w.start < end)
