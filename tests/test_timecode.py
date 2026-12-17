import json
from pathlib import Path

import pytest
from helpers import timed_words

from legendas.runner import Runner
from legendas.steps import assemble, load_builtin_steps, timecode
from legendas.steps.base import Progress, StepError, get_spec
from legendas.subs.srt import parse_srt
from legendas.subs.txt import parse_txt
from legendas.transcript import Transcript, save_transcript

SAMPLE = (Path(__file__).parent / "fixtures" / "sample_pt.txt").read_text(encoding="utf-8")


def make_job(store, fps=25.0):
    job = store.create("t", None, "pt-PT")
    ws = timed_words(SAMPLE)
    save_transcript(Transcript("pt", "pt-PT", ws[-1].end, ws, []), store.job_dir(job.id) / "transcricao.json")
    job = store.update_job(job.id, media={"fps": fps, "audio_s": ws[-1].end})
    progress = Progress(store, job.id, "assemble", min_interval=0)
    assemble.assemble_step(store.get(job.id), store.job_dir(job.id), progress)  # o fluxo real: a etapa 4 gera o TXT
    return store.get(job.id), ws


def run(store, job):
    timecode.timecode_step(store.get(job.id), store.job_dir(job.id), Progress(store, job.id, "timecode", min_interval=0))


def blocks_of(store, job):
    return parse_txt((store.job_dir(job.id) / "legenda.txt").read_text(encoding="utf-8"))


def write_blocks(store, job, blocks):
    text = "".join("\r\n".join(lines) + "\r\n\r\n" for lines in blocks)
    (store.job_dir(job.id) / "legenda.txt").write_text(text, encoding="utf-8", newline="")


def srt_cues(store, job):
    return parse_srt((store.job_dir(job.id) / "legenda.srt").read_text(encoding="utf-8"))


def report(store, job):
    return json.loads((store.job_dir(job.id) / "legenda_srt_relatorio.json").read_text())


def test_unedited_txt_gives_the_same_text_and_the_times_of_the_transcript(store):
    job, ws = make_job(store)
    run(store, job)
    cues, blocks = srt_cues(store, job), blocks_of(store, job)
    assert [c.lines for c in cues] == blocks
    assert cues[0].start == pytest.approx(ws[0].start, abs=0.002) and cues[-1].end <= ws[-1].end + 0.002
    assert all(a.start <= b.start for a, b in zip(cues, cues[1:]))
    assert report(store, job)["cues"] == len(cues) and report(store, job)["interpolated"] == 0


def test_srt_is_crlf_utf8_without_bom(store):
    job, _ = make_job(store)
    run(store, job)
    raw = (store.job_dir(job.id) / "legenda.srt").read_bytes()
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"") and not raw.startswith(b"\xef\xbb\xbf")


def test_a_corrected_word_keeps_the_time(store):
    job, _ = make_job(store)
    run(store, job)
    before = [(c.start, c.end) for c in srt_cues(store, job)]
    blocks = blocks_of(store, job)
    middle = len(blocks) // 2
    lines = blocks[middle]
    words_in_first_line = lines[0].split()
    words_in_first_line[len(words_in_first_line) // 2] = "corrigida"  # Pam consertou uma palavra do meio
    blocks[middle] = [" ".join(words_in_first_line)] + lines[1:]
    write_blocks(store, job, blocks)
    run(store, job)
    after = [(c.start, c.end) for c in srt_cues(store, job)]
    assert after == before and report(store, job)["interpolated"] == 0


def test_merging_two_blocks_gives_one_cue_spanning_both(store):
    job, _ = make_job(store)
    run(store, job)
    original = srt_cues(store, job)
    blocks = blocks_of(store, job)
    merged = blocks[:3] + [blocks[3] + blocks[4]] + blocks[5:]  # Pam juntou os blocos 4 e 5
    write_blocks(store, job, merged)
    run(store, job)
    cues = srt_cues(store, job)
    assert len(cues) == len(original) - 1
    assert cues[3].start == original[3].start and cues[3].end == pytest.approx(original[4].end, abs=0.002)


def test_splitting_a_block_keeps_the_start_and_the_end(store):
    job, _ = make_job(store)
    run(store, job)
    original = srt_cues(store, job)
    blocks = blocks_of(store, job)
    two_line = next(i for i, b in enumerate(blocks) if len(b) == 2)
    split = blocks[:two_line] + [[blocks[two_line][0]], [blocks[two_line][1]]] + blocks[two_line + 1 :]
    write_blocks(store, job, split)
    run(store, job)
    cues = srt_cues(store, job)
    assert len(cues) == len(original) + 1
    assert cues[two_line].start == original[two_line].start
    assert cues[two_line + 1].end == pytest.approx(original[two_line].end, abs=0.002)
    assert cues[two_line].end <= cues[two_line + 1].start


def test_a_brand_new_block_is_timed_between_its_neighbours_and_counted_as_interpolated(store):
    job, _ = make_job(store)
    run(store, job)
    original = srt_cues(store, job)
    blocks = blocks_of(store, job)
    write_blocks(store, job, blocks[:5] + [["texto totalmente novo aqui"]] + blocks[5:])
    run(store, job)
    cues = srt_cues(store, job)
    assert len(cues) == len(original) + 1 and report(store, job)["interpolated"] == 1
    assert cues[4].end <= cues[5].start <= cues[5].end <= cues[6].start + 0.002


def test_longer_lines_written_by_pam_are_counted_not_rejected(store):
    job, _ = make_job(store)
    blocks = blocks_of(store, job)
    blocks[2] = ["x" * 46]
    write_blocks(store, job, blocks)
    run(store, job)
    assert report(store, job)["rule_violations"] >= 1 and len(srt_cues(store, job)) == len(blocks)


def test_the_minimum_gap_follows_the_job_frame_rate(store):
    job, _ = make_job(store, fps=30.0)
    run(store, job)
    cues = srt_cues(store, job)
    assert all(b.start - a.end >= 2 / 30 - 0.0011 for a, b in zip(cues, cues[1:]))


def test_empty_txt_gives_an_empty_srt(store):
    job, _ = make_job(store)
    (store.job_dir(job.id) / "legenda.txt").write_text("", encoding="utf-8")
    run(store, job)
    assert (store.job_dir(job.id) / "legenda.srt").read_text(encoding="utf-8") == "" and report(store, job)["cues"] == 0
    assert store.get(job.id).step("timecode").message == "Nenhuma legenda: o texto está vazio."


def test_rerun_after_user_edit_keeps_a_backup(store):
    job, _ = make_job(store)
    run(store, job)
    (store.job_dir(job.id) / "legenda.srt").write_text("1\r\n00:00:01,000 --> 00:00:02,000\r\neditado por Pam\r\n\r\n", encoding="utf-8")
    run(store, job)
    backups = list(store.job_dir(job.id).glob("legenda.anterior-*.srt"))
    assert len(backups) == 1 and "editado por Pam" in backups[0].read_text(encoding="utf-8")


def test_unreadable_transcript_and_wordless_transcript_are_clear_errors(store):
    job, _ = make_job(store)
    save_transcript(Transcript("pt", "pt-PT", 10.0, [], []), store.job_dir(job.id) / "transcricao.json")
    with pytest.raises(StepError, match="palavras"):
        run(store, job)
    (store.job_dir(job.id) / "transcricao.json").write_text("{", encoding="utf-8")
    with pytest.raises(StepError, match="Não consegui ler a transcrição"):
        run(store, job)


def test_timecode_is_a_light_step_that_needs_the_txt_and_the_transcript(registry):
    load_builtin_steps()
    spec = get_spec("timecode")
    assert (spec.number, spec.label, spec.heavy, spec.requires) == (5, "Marcar timecode", False, ("legenda.txt", "transcricao.json"))


def test_runner_refuses_timecode_without_the_txt(store, registry):
    load_builtin_steps()
    job = store.create("t", None, "pt-PT")
    with pytest.raises(StepError, match="Falta: legenda.txt"):
        Runner(store, spawn=lambda *a, **k: None).start(job.id, "timecode")
