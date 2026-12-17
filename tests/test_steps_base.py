import os
from pathlib import Path

import pytest

from legendas.__main__ import main
from legendas.steps import demo, load_builtin_steps
from legendas.steps.base import (
    Progress,
    StepError,
    StepSpec,
    all_specs,
    ensure_free_space,
    get_spec,
    publish_output,
    register,
    run_step,
)


def spec(fn, name="t1", number=1, heavy=False, requires=()):
    return StepSpec(name=name, number=number, label="Teste", heavy=heavy, run=fn, requires=requires)


def test_run_step_marks_done_and_keeps_last_message(store, registry):
    def ok(job, job_dir, progress):
        progress.report(1.0, "tudo certo")

    register(spec(ok))
    store.create("t", None, "en")
    run_step(store, "t", "t1")
    st = store.get("t").step("t1")
    assert (st.status, st.progress, st.message, st.pid) == ("done", 1.0, "tudo certo", None)
    assert st.started_at and st.finished_at


def test_step_runs_with_its_own_pid_and_running_status(store, registry):
    seen = {}

    def peek(job, job_dir, progress):
        st = store.get(job.id).step("t1")
        seen["state"] = (st.status, st.pid)

    register(spec(peek))
    store.create("t", None, "en")
    run_step(store, "t", "t1")
    assert seen["state"] == ("running", os.getpid())


def test_demo_step_runs_and_writes_its_file(store, registry, monkeypatch):
    monkeypatch.setattr(demo, "DELAY", 0)
    register(demo.SPEC)
    store.create("t", None, "en")
    run_step(store, "t", "demo")
    st = store.get("t").step("demo")
    assert (st.status, st.progress) == ("done", 1.0)
    assert (store.job_dir("t") / "demo.txt").exists()


def test_step_error_sets_message(store, registry):
    def boom(job, job_dir, progress):
        raise StepError("Falta o áudio.")

    register(spec(boom))
    store.create("t", None, "en")
    run_step(store, "t", "t1")
    st = store.get("t").step("t1")
    assert (st.status, st.message, st.pid) == ("error", "Falta o áudio.", None)


def test_unexpected_exception_logs_traceback(store, registry):
    def boom(job, job_dir, progress):
        raise RuntimeError("quebrou")

    register(spec(boom))
    store.create("t", None, "en")
    run_step(store, "t", "t1")
    st = store.get("t").step("t1")
    assert st.status == "error" and st.message.startswith("Erro inesperado")
    assert "Traceback" in (store.job_dir("t") / "logs" / "t1.log").read_text()


def test_progress_is_throttled(store, monkeypatch):
    store.create("t", None, "en")
    writes = []
    original = store.update_step
    monkeypatch.setattr(store, "update_step", lambda *a, **k: writes.append(k) or original(*a, **k))
    clock = iter(i * 0.001 for i in range(1000))  # 100 chamadas em 0,1 s
    progress = Progress(store, "t", "t1", min_interval=0.5, now=lambda: next(clock))
    for i in range(100):
        progress.report(i / 200)
    assert len(writes) == 1
    progress.report(1.0)
    assert len(writes) == 2 and writes[-1]["progress"] == 1.0


def test_progress_clamps_fraction(store):
    store.create("t", None, "en")
    progress = Progress(store, "t", "t1", min_interval=0)
    progress.report(1.7)
    assert store.get("t").step("t1").progress == 1.0
    progress.report(-0.5)
    assert store.get("t").step("t1").progress == 0.0


def test_publish_first_time_creates_file_and_records_hash(store):
    store.create("t", None, "en")
    job_dir = store.job_dir("t")
    tmp = job_dir / "legenda.srt.part"
    tmp.write_text("v1")
    publish_output(store, "t", tmp, "legenda.srt")
    assert (job_dir / "legenda.srt").read_text() == "v1" and not tmp.exists()
    assert "legenda.srt" in store.get("t").outputs
    assert list(job_dir.glob("legenda.anterior-*")) == []


def test_publish_replaces_untouched_file_without_backup(store):
    store.create("t", None, "en")
    job_dir = store.job_dir("t")
    for text in ("v1", "v2"):
        tmp = job_dir / "legenda.srt.part"
        tmp.write_text(text)
        publish_output(store, "t", tmp, "legenda.srt")
    assert (job_dir / "legenda.srt").read_text() == "v2"
    assert list(job_dir.glob("legenda.anterior-*")) == []


def test_publish_archives_file_edited_by_user(store):
    store.create("t", None, "en")
    job_dir = store.job_dir("t")
    tmp = job_dir / "legenda.srt.part"
    tmp.write_text("v1")
    publish_output(store, "t", tmp, "legenda.srt")
    (job_dir / "legenda.srt").write_text("editado por Pam")
    tmp.write_text("v2")
    publish_output(store, "t", tmp, "legenda.srt")
    backups = list(job_dir.glob("legenda.anterior-*.srt"))
    assert len(backups) == 1 and backups[0].read_text() == "editado por Pam"
    assert (job_dir / "legenda.srt").read_text() == "v2"


def test_publish_archives_existing_file_with_unknown_origin(store):
    store.create("t", None, "en")
    job_dir = store.job_dir("t")
    (job_dir / "legenda.srt").write_text("de Pam")  # nenhum registro de que a ferramenta o gerou
    tmp = job_dir / "legenda.srt.part"
    tmp.write_text("v1")
    publish_output(store, "t", tmp, "legenda.srt")
    assert [b.read_text() for b in job_dir.glob("legenda.anterior-*.srt")] == ["de Pam"]


def test_publish_rejects_paths_outside_the_job_dir(store):
    store.create("t", None, "en")
    tmp = store.job_dir("t") / "x.part"
    tmp.write_text("x")
    with pytest.raises(ValueError):
        publish_output(store, "t", tmp, "../fora.srt")


def test_ensure_free_space_refuses():
    with pytest.raises(StepError, match="Espaço insuficiente"):
        ensure_free_space(Path("."), 1 * 1024**3, free_bytes=lambda p: 5 * 1024**3)  # sobraria 4 GB < 5 GB


def test_ensure_free_space_allows_when_reserve_is_kept():
    ensure_free_space(Path("."), 1 * 1024**3, free_bytes=lambda p: 7 * 1024**3)  # sobram 6 GB


def test_registry_orders_by_number_and_rejects_unknown(registry):
    register(spec(lambda *a: None, name="b", number=4))
    register(spec(lambda *a: None, name="a", number=1))
    assert [s.name for s in all_specs()] == ["a", "b"]
    assert get_spec("a").name == "a"
    with pytest.raises(KeyError):
        get_spec("nada")


def test_demo_step_is_only_loaded_with_env(registry, monkeypatch):
    monkeypatch.delenv("LEGENDAS_DEMO", raising=False)
    load_builtin_steps()
    assert [s.name for s in all_specs()] == ["extract", "transcribe", "assemble", "timecode"]
    monkeypatch.setenv("LEGENDAS_DEMO", "1")
    load_builtin_steps()
    assert [s.name for s in all_specs()] == ["demo", "extract", "transcribe", "assemble", "timecode"]


def test_cli_run_step_exit_codes(store, registry, monkeypatch, capsys):
    def ok(job, job_dir, progress):
        pass

    def bad(job, job_dir, progress):
        raise StepError("não deu")

    register(spec(ok, name="ok"))
    register(spec(bad, name="bad"))
    store.create("t", None, "en")
    job_dir = str(store.job_dir("t"))
    assert main(["run-step", job_dir, "ok"]) == 0
    assert main(["run-step", job_dir, "bad"]) == 1
    assert main(["run-step", job_dir, "nada"]) == 2
    assert "Etapa desconhecida" in capsys.readouterr().err
