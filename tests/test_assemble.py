import json
from pathlib import Path

import pytest
from helpers import timed_words, words

from legendas.fsio import write_json_atomic
from legendas.runner import Runner
from legendas.steps import assemble, load_builtin_steps
from legendas.steps.base import Progress, StepError, get_spec
from legendas.subs.profiles import get_profile
from legendas.subs.srt import Cue
from legendas.subs.txt import parse_txt
from legendas.subs.timing import check_hard_rules
from legendas.transcript import Transcript, save_transcript

SAMPLE = (Path(__file__).parent / "fixtures" / "sample_pt.txt").read_text(encoding="utf-8")


def make_job(store, variant="pt-PT", text="O contato foi rápido. " + SAMPLE, fps=25.0):
    job = store.create("t", None, variant)
    ws = timed_words(text)
    save_transcript(Transcript("pt", variant, ws[-1].end, ws, []), store.job_dir(job.id) / "transcricao.json")
    return store.update_job(job.id, media={"fps": fps, "audio_s": ws[-1].end})


def run(store, job):
    progress = Progress(store, job.id, "assemble", min_interval=0)
    assemble.assemble_step(store.get(job.id), store.job_dir(job.id), progress)


def txt_of(store, job):
    return (store.job_dir(job.id) / "legenda.txt").read_text(encoding="utf-8")


def cues_of(store, job):
    return [Cue(i, 0.0, 1.0, lines) for i, lines in enumerate(parse_txt(txt_of(store, job)), start=1)]


def test_assemble_writes_the_txt_without_timecode_and_a_report(store):
    job = make_job(store)
    run(store, job)
    raw = (store.job_dir(job.id) / "legenda.txt").read_bytes()
    assert b"\r\n" in raw and b"-->" not in raw and not raw.startswith(b"\xef\xbb\xbf")  # CRLF, sem tempos, sem BOM
    cues = cues_of(store, job)
    profile = get_profile("pt-PT")
    assert len(cues) > 20 and all(len(c.lines) <= profile.max_lines and all(len(l) <= profile.max_chars_per_line for l in c.lines) for c in cues)
    report = json.loads((store.job_dir(job.id) / "legenda_relatorio.json").read_text())
    assert set(report) == {"cues", "too_long", "clamped"} and report["cues"] == len(cues) and report["too_long"] == 0
    saved = store.get(job.id)
    assert {"legenda.txt", "legenda_relatorio.json"} <= set(saved.outputs) and "legenda.srt" not in saved.outputs
    assert not (store.job_dir(job.id) / "legenda.srt").exists()  # o .srt é a etapa 5
    assert saved.step("assemble").message == f"{len(cues)} legendas montadas."


def test_spelling_follows_the_variant(store):
    job = make_job(store, "pt-PT", text="O contato foi rápido. A recepção acabou.")
    run(store, job)
    text = txt_of(store, job)
    assert "contacto" in text and "receção" in text and "contato" not in text


def test_brazilian_variant_gets_brazilian_spelling(store):
    job = make_job(store, "pt-BR", text="O contacto foi rápido. A receção acabou.")
    run(store, job)
    text = txt_of(store, job)
    assert "contato" in text and "recepção" in text and "contacto" not in text


def test_rerun_after_user_edit_keeps_a_backup(store):
    job = make_job(store)
    run(store, job)
    path = store.job_dir(job.id) / "legenda.txt"
    path.write_text("editado por Pam\r\n\r\n", encoding="utf-8")
    run(store, job)
    backups = list(store.job_dir(job.id).glob("legenda.anterior-*.txt"))
    assert len(backups) == 1 and "editado por Pam" in backups[0].read_text(encoding="utf-8")
    assert "editado por Pam" not in txt_of(store, job)


def test_empty_transcript_produces_empty_srt_without_error(store):  # Review Focus 1
    job = store.create("t", None, "pt-PT")
    save_transcript(Transcript("pt", "pt-PT", 60.0, [], []), store.job_dir(job.id) / "transcricao.json")
    run(store, job)
    assert txt_of(store, job) == "" and parse_txt(txt_of(store, job)) == []
    report = json.loads((store.job_dir(job.id) / "legenda_relatorio.json").read_text())
    assert report["cues"] == 0
    assert store.get(job.id).step("assemble").message == "Nenhuma legenda: a transcrição não tem fala."


def test_unreadable_transcript_is_a_clear_error(store):
    job = store.create("t", None, "pt-PT")
    (store.job_dir(job.id) / "transcricao.json").write_text("{", encoding="utf-8")
    with pytest.raises(StepError, match="Não consegui ler a transcrição"):
        run(store, job)


def test_hard_rule_violation_is_reported_as_an_error_not_hidden(store, monkeypatch):
    job = make_job(store)
    monkeypatch.setattr(assemble, "build_cues", lambda words, profile, lang: [Cue(1, 0.0, 2.0, ["a", "b", "c"])])
    with pytest.raises(StepError, match="Regras de legenda violadas"):
        run(store, job)
    assert not (store.job_dir(job.id) / "legenda.txt").exists()


def test_assemble_is_a_light_step_that_needs_the_transcript(registry):
    load_builtin_steps()
    spec = get_spec("assemble")
    assert (spec.number, spec.label, spec.heavy, spec.requires) == (4, "Montar legendas", False, ("transcricao.json",))


def test_runner_refuses_assemble_without_a_transcript(store, registry):
    load_builtin_steps()
    job = store.create("t", None, "pt-PT")
    with pytest.raises(StepError, match="Falta: transcricao.json"):
        Runner(store, spawn=lambda *a, **k: None).start(job.id, "assemble")


def _music_json(store, job, windows):
    rows = [{"start": float(t), "speech": sp, "singing": si, "music": mu} for t, sp, si, mu in windows]
    write_json_atomic(store.job_dir(job.id) / "musica.json", {"version": 1, "windows": rows})


def make_music_job(store):
    job = store.create("t", None, "pt-PT")
    ws = words("boa noite a todos", start=1.0) + words("la la la la", start=25.0) + words("até logo", start=80.0)
    save_transcript(Transcript("pt", "pt-PT", 100.0, ws, []), store.job_dir(job.id) / "transcricao.json")
    store.update_job(job.id, media={"fps": 25.0, "audio_s": 100.0})
    sung = [(t, 0.0, 0.5, 0.9) for t in (20, 25, 30)]  # canto de 22,5 s a 37,5 s
    instrumental = [(t, 0.0, 0.0, 0.9) for t in (45, 50, 55, 60)]  # música sem canto de 47,5 s a 67,5 s
    _music_json(store, job, sung + instrumental)
    return job


def test_assemble_marks_sung_cues_and_adds_lone_notes(store):
    job = make_music_job(store)
    run(store, job)
    assert parse_txt(txt_of(store, job)) == [["boa noite a todos"], ["♪ la la la la ♪"], ["♪"], ["até logo"]]
    report = json.loads((store.job_dir(job.id) / "legenda_relatorio.json").read_text())
    assert report["cues"] == 4 and report["sung_cues"] == 1 and report["note_cues"] == 1


def test_assemble_without_musica_json_is_unchanged(store):
    job = make_music_job(store)
    (store.job_dir(job.id) / "musica.json").unlink()
    run(store, job)
    assert all("♪" not in line for block in parse_txt(txt_of(store, job)) for line in block)
    report = json.loads((store.job_dir(job.id) / "legenda_relatorio.json").read_text())
    assert set(report) == {"cues", "too_long", "clamped"}
