"""Montar as legendas a partir das palavras com tempo.

Programação dinâmica: para cada ponto do texto, acha o jeito mais barato de dividir tudo o que veio antes.
Uma legenda é válida se cabe em até 2 linhas e dura no máximo `max_duration`; o custo prefere cortar depois
de pontuação ou de uma pausa, evita terminar em artigo/preposição e evita juntar frases separadas."""

from legendas.subs.linebreak import break_lines, lines_needed
from legendas.subs.profiles import StyleProfile
from legendas.subs.rules import NO_END
from legendas.subs.srt import Cue
from legendas.transcript import Word

SENTENCE_END = ".?!…"
CLAUSE_END = ",;:"
CLOSING = "\"')”’»]"

MAX_WORDS_PER_CUE = 30
CUE_BASE = 2.0  # cada legenda custa um pouco: evita picotar
TWO_LINE_PENALTY = 1.0
SHORT_CUE_S = 1.2
SHORT_CUE_PENALTY = 1.0
CUT_AFTER_SENTENCE = 0.0
CUT_AFTER_PAUSE = 1.0
CUT_AFTER_CLAUSE = 2.0
CUT_MID_SENTENCE = 10.0
NO_END_PENALTY = 30.0
JOIN_SENTENCES_PENALTY = 8.0  # juntar duas frases na mesma legenda
JOIN_ACROSS_PAUSE_PENALTY = 16.0  # manter na tela uma legenda durante uma pausa longa
FORCED_CUE_COST = 50.0  # palavra que não cabe de jeito nenhum: fica sozinha


def _last_char(text: str) -> str:
    return text.rstrip(CLOSING)[-1:]


def build_cues(words: list[Word], profile: StyleProfile, lang: str) -> list[Cue]:
    n = len(words)
    if n == 0:
        return []
    texts = [w.text for w in words]
    lengths = [len(t) for t in texts]
    no_end = NO_END.get(lang, frozenset())
    max_chars = profile.max_chars_per_line

    def gap(k: int) -> float:  # pausa entre a palavra k e a k+1
        return words[k + 1].start - words[k].end

    def join_penalty(k: int) -> float:  # custo de manter as palavras k e k+1 na mesma legenda
        penalty = 0.0
        if _last_char(texts[k]) in SENTENCE_END:
            penalty = JOIN_SENTENCES_PENALTY
        if gap(k) > profile.pause_split_s:
            penalty = max(penalty, JOIN_ACROSS_PAUSE_PENALTY)
        return penalty

    def cut_cost(i: int) -> float:  # custo de terminar uma legenda na palavra i-1 (há palavra depois)
        last = _last_char(texts[i - 1])
        options = [CUT_MID_SENTENCE]
        if last and last in SENTENCE_END:
            options.append(CUT_AFTER_SENTENCE)
        elif last and last in CLAUSE_END:
            options.append(CUT_AFTER_CLAUSE)
        if gap(i - 1) > profile.pause_split_s:
            options.append(CUT_AFTER_PAUSE)
        cost = min(options)
        if last not in SENTENCE_END + CLAUSE_END and texts[i - 1].lower() in no_end:
            cost += NO_END_PENALTY
        return cost

    inf = float("inf")
    best = [inf] * (n + 1)
    previous = [0] * (n + 1)
    best[0] = 0.0
    for i in range(1, n + 1):
        tail_cost = cut_cost(i) if i < n else 0.0
        total_chars = -1
        internal = 0.0
        for j in range(i - 1, max(-1, i - 1 - MAX_WORDS_PER_CUE), -1):
            total_chars += lengths[j] + 1
            if total_chars > 2 * max_chars + 1:
                break
            if j < i - 1:
                internal += join_penalty(j)
            duration = words[i - 1].end - words[j].start
            if duration > profile.max_duration:
                break
            needed = lines_needed(texts[j:i], max_chars)
            if needed is None:
                break
            cost = best[j] + CUE_BASE + internal + tail_cost
            cost += TWO_LINE_PENALTY if needed == 2 else 0.0
            cost += SHORT_CUE_PENALTY if duration < SHORT_CUE_S else 0.0
            if cost < best[i]:
                best[i], previous[i] = cost, j
        if best[i] == inf:  # nenhuma legenda válida termina aqui: a palavra fica sozinha
            best[i], previous[i] = best[i - 1] + FORCED_CUE_COST + tail_cost, i - 1

    spans = []
    i = n
    while i > 0:
        spans.append((previous[i], i))
        i = previous[i]
    spans.reverse()

    cues = []
    for index, (j, i) in enumerate(spans, start=1):
        text = " ".join(texts[j:i])
        lines = break_lines(text, max_chars, lang)
        flags: list[str] = []
        if lines is None:
            lines, flags = [text], ["too_long"]
        start, end = words[j].start, words[i - 1].end
        if end - start > profile.max_duration:
            end, flags = start + profile.max_duration, flags + ["duration_clamped"]
        cues.append(Cue(index, start, end, lines, flags))
    return cues
