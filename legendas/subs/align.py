"""Alinhar o texto das legendas (revisado por Pam) à transcrição com tempo.

O texto e a transcrição são comparados palavra a palavra (`difflib`): palavras iguais herdam o tempo da
transcrição; palavras trocadas ocupam o trecho das que substituíram; palavras novas ficam espalhadas entre as
vizinhas. Assim, corrigir erros de escrita não perde o tempo, e o timecode vem da fala de verdade."""

from dataclasses import dataclass
from difflib import SequenceMatcher

from legendas.evalwer import normalize
from legendas.transcript import Word

NEW_WORD_S = 0.35  # duração dada às palavras novas que ficam depois da última palavra transcrita


@dataclass(frozen=True)
class BlockTiming:
    start: float
    end: float
    matched: int  # palavras do bloco que existem iguais na transcrição
    total: int  # palavras do bloco (sem pontuação solta)


def _key(text: str) -> str:
    return "".join(normalize(text))


def _spread(lengths: list[int], start: float, end: float) -> list[tuple[float, float]]:
    """Reparte [start, end] entre as palavras, em proporção ao tamanho de cada uma."""
    total = sum(n + 1 for n in lengths)
    width = max(end - start, 0.0)
    spans, t = [], start
    for n in lengths:
        step = width * (n + 1) / total
        spans.append((t, t + step))
        t += step
    return spans


def align_blocks(blocks: list[list[str]], words: list[Word]) -> list[BlockTiming]:
    if not blocks:
        return []
    if not words:
        raise ValueError("A transcrição não tem palavras com tempo para alinhar.")

    tokens: list[tuple[str, int, int]] = []  # (palavra normalizada, tamanho original, bloco)
    for block_index, lines in enumerate(blocks):
        for line in lines:
            for token in line.split():
                key = _key(token)
                if key:  # pontuação solta ("...", "-") não entra no alinhamento
                    tokens.append((key, len(token), block_index))
    n = len(tokens)
    starts, ends, exact = [0.0] * n, [0.0] * n, [False] * n

    if n:
        text_keys = [key for key, _, _ in tokens]
        lengths = [size for _, size, _ in tokens]
        spoken_keys = [_key(w.text) for w in words]
        for op, i1, i2, j1, j2 in SequenceMatcher(None, text_keys, spoken_keys, autojunk=False).get_opcodes():
            if op == "equal":
                for k in range(i2 - i1):
                    word = words[j1 + k]
                    starts[i1 + k], ends[i1 + k], exact[i1 + k] = word.start, word.end, True
            elif op == "replace":  # palavras do texto no lugar de palavras faladas
                spans = _spread(lengths[i1:i2], words[j1].start, words[j2 - 1].end)
                for k, (s, e) in enumerate(spans):
                    starts[i1 + k], ends[i1 + k] = s, e
            elif op == "delete":  # palavras só do texto (novas): ficam entre as vizinhas
                left = words[j1 - 1].end if j1 > 0 else 0.0
                right = words[j1].start if j1 < len(words) else left + NEW_WORD_S * (i2 - i1)
                for k, (s, e) in enumerate(_spread(lengths[i1:i2], left, max(right, left))):
                    starts[i1 + k], ends[i1 + k] = s, e
            # "insert" = palavras faladas que o texto não tem: ignoradas

        for k in range(1, n):  # os tempos nunca andam para trás
            starts[k] = max(starts[k], starts[k - 1])
        for k in range(n):
            ends[k] = max(ends[k], starts[k], ends[k - 1] if k else 0.0)

    by_block: dict[int, list[int]] = {}
    for k, (_, _, block_index) in enumerate(tokens):
        by_block.setdefault(block_index, []).append(k)
    timings: list[BlockTiming] = []
    previous_end = 0.0
    for block_index in range(len(blocks)):
        indexes = by_block.get(block_index)
        if not indexes:  # bloco sem palavras alinháveis: fica parado no fim do anterior
            timings.append(BlockTiming(previous_end, previous_end, 0, 0))
            continue
        start, end = starts[indexes[0]], ends[indexes[-1]]
        timings.append(BlockTiming(start, end, sum(exact[k] for k in indexes), len(indexes)))
        previous_end = end
    return timings
