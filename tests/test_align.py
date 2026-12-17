import random
import time

import pytest
from helpers import words

from legendas.subs.align import BlockTiming, align_blocks

TEXT = "Eu não sabia, que ele ia voltar tão cedo."


def transcript():
    return words(TEXT, step=0.4)  # a palavra k começa em 0,4·k e termina 0,36 depois


def test_identical_text_gets_exact_times_and_everything_matched():
    ws = transcript()
    blocks = [["Eu não sabia,", "que ele ia"], ["voltar tão cedo."]]
    first, second = align_blocks(blocks, ws)
    assert (first.start, first.end) == (ws[0].start, ws[5].end) and (first.matched, first.total) == (6, 6)
    assert (second.start, second.end) == (ws[6].start, ws[8].end) and (second.matched, second.total) == (3, 3)


def test_a_corrected_word_keeps_the_block_time():
    ws = words("Eu nao sabia que ele ia voltar", step=0.4)  # o modelo errou "não"
    [block] = align_blocks([["Eu não sabia que", "ele ia voltar"]], ws)
    assert (block.start, block.end) == (ws[0].start, ws[-1].end) and (block.matched, block.total) == (6, 7)


def test_a_replaced_word_is_timed_inside_the_span_of_the_words_it_replaced():
    ws = words("a casa azul fica longe", step=1.0)
    first, second = align_blocks([["a casa"], ["verde fica longe"]], ws)
    assert second.start >= ws[1].end - 1e-9 and second.start <= ws[2].end  # "verde" ocupa o lugar de "azul"
    assert first.end == ws[1].end and second.end == ws[4].end


def test_inserted_words_get_times_between_their_neighbours():
    ws = words("Eu não sabia que ele ia voltar", step=0.4)
    a, mid, c = align_blocks([["Eu não sabia"], ["mesmo assim"], ["que ele ia voltar"]], ws)
    assert (mid.matched, mid.total) == (0, 2)
    assert a.end <= mid.start <= mid.end <= c.start + 1e-9


def test_merged_blocks_and_split_blocks_keep_the_right_times():
    ws = words("um dois três quatro cinco seis", step=1.0)
    [merged] = align_blocks([["um dois três", "quatro cinco seis"]], ws)
    assert (merged.start, merged.end) == (ws[0].start, ws[5].end)
    a, b = align_blocks([["um dois"], ["três quatro cinco seis"]], ws)
    assert a.end == ws[1].end and b.start == ws[2].start


def test_words_the_text_dropped_do_not_break_anything():
    ws = words("um dois três quatro cinco seis", step=1.0)
    first, second = align_blocks([["um dois"], ["quatro seis"]], ws)
    assert (first.start, first.end) == (ws[0].start, ws[1].end) and (second.start, second.end) == (ws[3].start, ws[5].end)


def test_words_added_before_the_first_and_after_the_last_word():
    ws = words("meio do filme", step=1.0, start=10.0)
    first, last = align_blocks([["antes de tudo meio"], ["do filme depois de tudo"]], ws)
    assert 0.0 <= first.start <= ws[0].start + 1e-9 and last.end >= ws[-1].end - 1e-9
    assert first.end <= last.start + 1.0


def test_repeated_words_are_matched_in_order():
    ws = words("sim sim sim", step=1.0)
    timings = align_blocks([["sim"], ["sim"], ["sim"]], ws)
    assert [t.start for t in timings] == [w.start for w in ws] and all(t.matched == 1 for t in timings)


def test_blocks_without_words_to_align_sit_at_the_previous_end():
    ws = words("Olá mundo", step=1.0)
    first, middle, last = align_blocks([["Olá"], ["..."], ["mundo"]], ws)
    assert (middle.matched, middle.total) == (0, 0)
    assert middle.start == middle.end == first.end and last.start == ws[1].start


def test_nothing_to_align():
    assert align_blocks([], words("a b", step=1.0)) == []
    with pytest.raises(ValueError, match="palavras"):
        align_blocks([["a"]], [])


def test_times_never_go_backwards_even_with_shuffled_text():
    ws = words("um dois três quatro cinco seis sete oito nove dez", step=1.0)
    tokens = "um dois três quatro cinco seis sete oito nove dez".split()
    random.Random(5).shuffle(tokens)
    timings = align_blocks([tokens[:4], tokens[4:7], tokens[7:]], ws)
    assert all(t.end >= t.start for t in timings)
    assert all(a.start <= b.start and a.end <= b.end + 1e-9 for a, b in zip(timings, timings[1:]))


def test_eight_thousand_words_are_fast():
    rng = random.Random(11)
    vocab = [f"palavra{i}" for i in range(300)]
    spoken = [rng.choice(vocab) for _ in range(8000)]
    written = [w if rng.random() > 0.05 else "outra" for w in spoken]
    ws = words(" ".join(spoken), step=0.3)
    blocks = [written[i : i + 10] for i in range(0, len(written), 10)]
    started = time.monotonic()
    timings = align_blocks(blocks, ws)
    assert time.monotonic() - started < 10.0
    assert len(timings) == 800 and all(a.start <= b.start for a, b in zip(timings, timings[1:]))
    assert isinstance(timings[0], BlockTiming)
