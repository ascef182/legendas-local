"""Quebrar o texto de uma legenda em até duas linhas, de um jeito que se leia bem."""

from legendas.subs.rules import NO_END

PUNCTUATION_BREAK = ",;:.?!"
PUNCTUATION_BONUS = 40.0  # quebrar logo depois de pontuação é o mais natural
NO_END_PENALTY = 100.0  # terminar a linha de cima em artigo, preposição etc. é o pior
TOP_HEAVY_EXTRA = 0.5  # por caractere em que a linha de cima é mais longa que a de baixo
BALANCE_WEIGHT = 0.5  # por caractere de diferença entre as linhas


def _cost(top_words: list[str], bottom_words: list[str], no_end: frozenset[str]) -> float:
    top, bottom = " ".join(top_words), " ".join(bottom_words)
    difference = len(top) - len(bottom)
    cost = abs(difference) * BALANCE_WEIGHT + max(difference, 0) * TOP_HEAVY_EXTRA
    last = top_words[-1]
    if last[-1] in PUNCTUATION_BREAK:
        cost -= PUNCTUATION_BONUS
    elif last.lower() in no_end:
        cost += NO_END_PENALTY
    return cost


def lines_needed(word_texts: list[str], max_chars: int) -> int | None:
    """Em quantas linhas (1 ou 2) esse texto cabe; `None` se não couber em duas. Só olha tamanhos,
    então é rápido (concorda com `break_lines`, que também escolhe onde quebrar)."""
    total = sum(len(t) for t in word_texts) + len(word_texts) - 1
    if total <= max_chars:
        return 1
    prefix = -1
    for split in range(1, len(word_texts)):
        prefix += len(word_texts[split - 1]) + 1
        if prefix > max_chars:
            return None
        if total - prefix - 1 <= max_chars:
            return 2
    return None


def break_lines(text: str, max_chars: int, lang: str) -> list[str] | None:
    """`[texto]` se couber numa linha; senão a melhor divisão em duas linhas (cada uma com até `max_chars`);
    `None` se não houver divisão possível. Só divide em espaços, então "diz-lhe" fica inteiro."""
    words = text.split()
    joined = " ".join(words)
    if len(joined) <= max_chars:
        return [joined]
    no_end = NO_END.get(lang, frozenset())
    best: tuple[float, int] | None = None
    for i in range(1, len(words)):
        top_words, bottom_words = words[:i], words[i:]
        if len(" ".join(top_words)) > max_chars or len(" ".join(bottom_words)) > max_chars:
            continue
        candidate = (_cost(top_words, bottom_words, no_end), i)
        if best is None or candidate < best:
            best = candidate
    if best is None:
        return None
    return [" ".join(words[: best[1]]), " ".join(words[best[1] :])]
