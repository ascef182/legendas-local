"""Ajustar a ortografia do português à variante do filme (Portugal ou Brasil).

O modelo de transcrição mistura as duas. A tabela em `legendas/data/orthography_pt.csv` guarda só pares
sem ambiguidade; palavras como "fato"/"facto" (que mudam de sentido) ficam de fora de propósito.
Para acrescentar um par, basta uma linha nova nesse arquivo."""

import csv
import re
from functools import lru_cache
from pathlib import Path

DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "orthography_pt.csv"

_LETTERS = re.compile(r"[^\W\d_]+")  # palavras inteiras; o hífen separa ("contactar-te" → "contactar" + "te")


@lru_cache(maxsize=1)
def _tables() -> dict[str, dict[str, str]]:
    to_portugal: dict[str, str] = {}
    to_brazil: dict[str, str] = {}
    with open(DATA_FILE, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            pt, br = row["pt_pt"].strip(), row["pt_br"].strip()
            to_portugal[br] = pt
            to_brazil[pt] = br
    return {"pt-PT": to_portugal, "pt-BR": to_brazil}


def _match_case(original: str, replacement: str) -> str:
    if len(original) > 1 and original.isupper():
        return replacement.upper()
    if original[0].isupper():
        return replacement.capitalize()
    return replacement


def adapt_spelling(text: str, variant: str) -> str:
    table = _tables().get(variant)
    if table is None:  # inglês e qualquer outra variante: não mexe
        return text

    def replace(match: re.Match) -> str:
        word = match.group()
        target = table.get(word.lower())
        return word if target is None else _match_case(word, target)

    return _LETTERS.sub(replace, text)
