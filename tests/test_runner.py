import os
import shutil
import signal
import sys
import time
from pathlib import Path

import pytest

import legendas
from legendas.runner import HeavyStepBusy, Runner, StepAlreadyRunning, pid_alive
from legendas.steps.base import StepError, StepSpec, register

DEAD_PID = 999_999  # o macOS não passa de 99999


class FakeProcess:
    pid = 4321


class Spawner:
    """Troca subprocess.Popen: guarda os argumentos e, se pedido, simula o que o filho faz."""

    def __init__(self):
        self.args = None
        self.kwargs = None
        self.on_spawn = None

    def __call__(self, args, **kwargs):
        self.args, self.kwargs = args, kwargs
        if self.on_spawn:
            self.on_spawn()
        return FakeProcess()


@pytest.fixture
def spawner():
    return Spawner()


@pytest.fixture
def runner(store, spawner):
    return Runner(store, spawn=spawner)


def add_step(name, heavy=False, requires=()):
    register(StepSpec(name=name, number=1, label=name, heavy=heavy, run=lambda *a: None, requires=requires))


def test_pid_alive():
    assert pid_alive(os.getpid()) and not pid_alive(DEAD_PID)


def test_start_builds_caffeinate_command(store, runner, spawner, registry):
    add_step("light")
    store.create("t", None, "en")
    runner.start("t", "light")
    assert spawner.args == ["caffeinate", "-i", sys.executable, "-m", "legendas", "run-step", str(store.job_dir("t")), "light"]
    assert spawner.kwargs["start_new_session"] is True
    assert spawner.kwargs["cwd"] == Path(legendas.__file__).resolve().parent.parent


def test_start_without_caffeinate(store, spawner, registry):
    add_step("light")
    store.create("t", None, "en")
    Runner(store, spawn=spawner, caffeinate=False).start("t", "light")
    assert spawner.args[:3] == [sys.executable, "-m", "legendas"]


def test_start_marks_running_with_pid_and_prepares_log(store, runner, registry):
    add_step("light")
    store.create("t", None, "en")
    assert runner.start("t", "light") == 4321
    st = store.get("t").step("light")
    assert (st.status, st.pid) == ("running", 4321) and st.started_at
    assert (store.job_dir("t") / "logs").is_dir()


def test_start_does_not_overwrite_a_step_that_already_finished(store, runner, spawner, registry):
    add_step("light")
    store.create("t", None, "en")
    spawner.on_spawn = lambda: store.update_step("t", "light", status="done", progress=1.0, pid=None)
    runner.start("t", "light")
    st = store.get("t").step("light")
    assert (st.status, st.pid) == ("done", None)


def test_heavy_step_refused_while_another_job_runs_one(store, runner, registry):
    add_step("heavy", heavy=True)
    add_step("heavy2", heavy=True)
    store.create("a", None, "en")
    store.create("b", None, "en")
    store.update_step("a", "heavy", status="running", pid=os.getpid())
    with pytest.raises(HeavyStepBusy, match="Já há uma etapa pesada rodando"):
        runner.start("b", "heavy2")


def test_light_step_allowed_while_heavy_runs(store, runner, registry):
    add_step("heavy", heavy=True)
    add_step("light")
    store.create("a", None, "en")
    store.update_step("a", "heavy", status="running", pid=os.getpid())
    assert runner.start("a", "light") == 4321


def test_stale_heavy_step_does_not_block(store, runner, registry):
    add_step("heavy", heavy=True)
    store.create("a", None, "en")
    store.create("b", None, "en")
    store.update_step("a", "heavy", status="running", pid=DEAD_PID)
    assert runner.start("b", "heavy") == 4321


def test_missing_required_file_refused(store, runner, registry):
    add_step("transcribe", heavy=True, requires=("audio.wav",))
    store.create("t", None, "en")
    with pytest.raises(StepError, match="Falta: audio.wav. Rode a etapa anterior."):
        runner.start("t", "transcribe")


def test_same_step_twice_refused(store, runner, registry):
    add_step("light")
    store.create("t", None, "en")
    store.update_step("t", "light", status="running", pid=os.getpid())
    with pytest.raises(StepAlreadyRunning):
        runner.start("t", "light")


def test_reconcile_marks_dead_pid_interrupted_and_keeps_live_ones(store, runner, registry):
    add_step("light")
    store.create("dead", None, "en")
    store.create("alive", None, "en")
    store.update_step("dead", "light", status="running", pid=DEAD_PID)
    store.update_step("alive", "light", status="running", pid=os.getpid())
    runner.reconcile()
    dead = store.get("dead").step("light")
    assert (dead.status, dead.pid, dead.message) == ("interrupted", None, "Interrompido: o processo terminou sem concluir.")
    assert store.get("alive").step("light").status == "running"


def test_cancel_kills_process_group(store, runner, registry, monkeypatch):
    add_step("light")
    store.create("t", None, "en")
    store.update_step("t", "light", status="running", pid=31337)
    killed = []
    monkeypatch.setattr(os, "getpgid", lambda pid: 4242 if pid == 31337 else -1)
    monkeypatch.setattr(os, "killpg", lambda pgid, sig: killed.append((pgid, sig)))
    runner.cancel("t", "light")
    assert killed == [(4242, signal.SIGTERM)]
    st = store.get("t").step("light")
    assert (st.status, st.message, st.pid) == ("interrupted", "Cancelado por você.", None)


def test_cancel_when_process_is_already_gone_still_marks_interrupted(store, runner, registry):
    add_step("light")
    store.create("t", None, "en")
    store.update_step("t", "light", status="running", pid=DEAD_PID)
    runner.cancel("t", "light")
    assert store.get("t").step("light").status == "interrupted"


def test_real_subprocess_runs_demo_step_end_to_end(store, registry, monkeypatch):
    # Integração sem falsificar nada: o Runner abre de verdade `python -m legendas run-step`.
    from legendas.steps import demo

    monkeypatch.setenv("LEGENDAS_DEMO", "1")
    register(demo.SPEC)
    store.create("t", None, "en")
    Runner(store, caffeinate=False).start("t", "demo")
    deadline = time.time() + 20
    while time.time() < deadline and store.get("t").step("demo").status == "running":
        time.sleep(0.1)
    st = store.get("t").step("demo")
    assert (st.status, st.progress, st.pid) == ("done", 1.0, None)
    assert (store.job_dir("t") / "demo.txt").exists()


@pytest.mark.skipif(sys.platform != "darwin", reason="caffeinate é do macOS")
def test_caffeinate_exists_on_this_mac():
    assert shutil.which("caffeinate")
