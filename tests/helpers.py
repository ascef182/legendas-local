from legendas.transcript import Word


def words(text: str, step: float = 0.4, start: float = 0.0) -> list[Word]:
    """Uma Word por palavra do texto, com tempos sintéticos (texto puro, nenhum áudio): cada palavra
    começa `step` segundos depois da anterior e dura 90% disso."""
    return [Word(token, start + i * step, start + i * step + step * 0.9) for i, token in enumerate(text.split())]


def timed_words(text: str, step: float = 0.35, pause: float = 0.9, start: float = 0.0) -> list[Word]:
    """Como `words`, mas com uma pausa extra depois de cada palavra que termina uma frase (texto puro)."""
    out, t = [], start
    for token in text.split():
        out.append(Word(token, t, t + 0.3))
        t += step + (pause if token[-1] in ".?!" else 0.0)
    return out
