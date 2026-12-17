"""Marcar trechos com cara de "delírio" do modelo: repetição, fala impossível de rápida, palavra esticada.

Só marca para revisão; nunca apaga nem muda o texto."""

import re

from legendas.transcript import Flag, Word

REPEAT_MIN_COUNT = 4
MAX_PHRASE_WORDS = 5
FAST_WORDS_PER_S = 7.0
FAST_WINDOW_S = 5.0
LONG_WORD_S = 5.0

_NOT_WORD = re.compile(r"[^\w]+")


def _normalize(text: str) -> str:
    return _NOT_WORD.sub("", text.lower())


def _repetition_flags(words: list[Word], part: int | None) -> list[Flag]:
    # Posições das palavras com texto de verdade (pontuação solta não conta).
    positions = [i for i, w in enumerate(words) if _normalize(w.text)]
    tokens = [_normalize(words[i].text) for i in positions]
    flags: list[Flag] = []
    i = 0
    while i < len(tokens):
        best_count, best_n = 0, 0
        for n in range(1, MAX_PHRASE_WORDS + 1):
            phrase = tokens[i : i + n]
            if len(phrase) < n:
                break
            count = 1
            while tokens[i + count * n : i + (count + 1) * n] == phrase:
                count += 1
            if count >= REPEAT_MIN_COUNT and count * n > best_count * best_n:
                best_count, best_n = count, n
        if best_count:
            last = i + best_count * best_n - 1
            first_word, last_word = words[positions[i]], words[positions[last]]
            phrase_text = " ".join(words[positions[k]].text for k in range(i, i + best_n))
            flags.append(
                Flag("repetition", first_word.start, last_word.end, part, f'"{phrase_text}" repetido {best_count} vezes')
            )
            i = last + 1
        else:
            i += 1
    return flags


def _fast_speech_flags(words: list[Word], part: int | None) -> list[Flag]:
    limit = FAST_WORDS_PER_S * FAST_WINDOW_S
    flags: list[Flag] = []
    i, j = 0, 0
    while i < len(words):
        j = max(j, i)
        while j < len(words) and words[j].start < words[i].start + FAST_WINDOW_S:
            j += 1
        if j - i > limit:
            flags.append(
                Flag("fast_speech", words[i].start, words[j - 1].end, part, f"{j - i} palavras em {FAST_WINDOW_S:.0f} s")
            )
            i = j  # o próximo trecho marcado começa onde este terminou
        else:
            i += 1
    return flags


def _long_word_flags(words: list[Word], part: int | None) -> list[Flag]:
    return [
        Flag("long_word", w.start, w.end, part, f'"{w.text}" dura {w.end - w.start:.1f} s')
        for w in words
        if w.end - w.start > LONG_WORD_S
    ]


def find_suspect(words: list[Word], part: int | None = None) -> list[Flag]:
    flags = _repetition_flags(words, part) + _fast_speech_flags(words, part) + _long_word_flags(words, part)
    return sorted(flags, key=lambda f: (f.start, f.end))
