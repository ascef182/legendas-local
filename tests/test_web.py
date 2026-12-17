import webbrowser

import pytest

from legendas.__main__ import main
from legendas.runner import HeavyStepBusy, StepAlreadyRunning
from legendas.steps.base import StepError, StepSpec, register
from legendas.web.app import create_app


def make_film(root, name="a.mp4"):
    (root / name).write_text("texto-isca")  # arquivo de texto com nome de vídeo; nenhum vídeo é fabricado


def new_job(client, root, name="O Filme X", variant="pt-PT"):
    make_film(root)
    r = client.post("/novo", data={"name": name, "source": "a.mp4", "variant": variant}, follow_redirects=False)
    assert r.status_code == 303
    return r.headers["location"]


def test_index_empty_state(client):
    assert "Nenhum trabalho ainda." in client.get("/").text


def test_app_reconciles_orphan_steps_on_startup(client, runner):
    assert runner.reconciled == 1


def test_index_redirects_to_latest_job(client, root):
    new_job(client, root, name="Primeiro")
    location = new_job(client, root, name="Segundo")
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == location == "/jobs/segundo"


def test_new_form_lists_root_videos_and_variants(client, root):
    make_film(root)
    (root / "trabalhos").mkdir()
    (root / "trabalhos" / "b.mp4").write_text("x")
    html = client.get("/novo").text
    assert "a.mp4" in html and "b.mp4" not in html
    for label in ("Português de Portugal", "Português do Brasil", "Inglês"):
        assert label in html


def test_new_form_without_videos_explains(client):
    assert "Nenhum vídeo encontrado" in client.get("/novo").text


def test_create_job_redirects_and_shows_steps(client, root):
    page = client.get(new_job(client, root)).text
    for t in ("O Filme X", "Extrair áudio", "Transcrever", "Montar legendas", "Português de Portugal", "em breve"):
        assert t in page


def test_create_job_rejects_bad_input(client, root):
    make_film(root)
    ok = {"name": "X", "source": "a.mp4", "variant": "pt-PT"}
    assert client.post("/novo", data={**ok, "source": "../../etc/passwd"}).status_code == 422
    assert client.post("/novo", data={**ok, "source": "nao-existe.mp4"}).status_code == 422
    assert client.post("/novo", data={**ok, "variant": ""}).status_code == 422
    assert client.post("/novo", data={**ok, "variant": "es"}).status_code == 422
    assert client.post("/novo", data={**ok, "name": "  "}).status_code == 422
    assert "Escolha" in client.post("/novo", data={**ok, "variant": ""}).text


def test_implemented_steps_get_a_run_button_and_unimplemented_say_em_breve(client, root, registry):
    register(StepSpec(name="extract", number=1, label="Extrair áudio", heavy=True, run=lambda *a: None))
    page = client.get(new_job(client, root)).text
    assert page.count("em breve") == 3  # etapas 3, 5 e 6
    assert "/jobs/o-filme-x/steps/extract/start" in page and "/steps/transcribe/start" in page
    assert "/steps/assemble/start" in page


def test_start_calls_runner_and_redirects_back(client, runner, root):
    new_job(client, root)
    r = client.post("/jobs/o-filme-x/steps/extract/start", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/jobs/o-filme-x"
    assert runner.calls == [("o-filme-x", "extract")]


def test_cancel_calls_runner(client, runner, root):
    new_job(client, root)
    r = client.post("/jobs/o-filme-x/steps/extract/cancel", follow_redirects=False)
    assert r.status_code == 303 and runner.cancels == [("o-filme-x", "extract")]


@pytest.mark.parametrize(
    "error, status",
    [(HeavyStepBusy("Já há uma etapa pesada rodando."), 409), (StepAlreadyRunning("A etapa já está rodando."), 409),
     (StepError("Falta: audio.wav. Rode a etapa anterior."), 422)],
)
def test_runner_errors_show_message_with_status(client, runner, root, error, status):
    new_job(client, root)
    runner.error = error
    r = client.post("/jobs/o-filme-x/steps/extract/start")
    assert r.status_code == status and str(error) in r.text


def test_unknown_job_and_step_are_404(client, runner, root):
    assert client.get("/jobs/nada").status_code == 404
    assert client.post("/jobs/nada/steps/extract/start").status_code == 404
    new_job(client, root)
    runner.error = KeyError("nada")
    assert client.post("/jobs/o-filme-x/steps/nada/start").status_code == 404


def test_api_job_has_steps_and_disk(client, root):
    new_job(client, root)
    data = client.get("/api/jobs/o-filme-x").json()
    assert data["steps"]["extract"]["status"] == "pending" and set(data["steps"]) >= {"extract", "transcribe", "assemble"}
    assert isinstance(data["disk_free_bytes"], int) and data["disk_free_bytes"] > 0
    assert client.get("/api/jobs/nada").status_code == 404


def test_job_with_missing_source_still_renders(client, root):
    new_job(client, root)
    (root / "a.mp4").unlink()
    r = client.get("/jobs/o-filme-x")
    assert r.status_code == 200 and "não está mais na pasta" in r.text


def test_demo_mode_allows_job_without_film_and_lists_demo_step(settings, runner, registry, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("LEGENDAS_DEMO", "1")
    client = TestClient(create_app(settings, runner))
    assert "sem filme" in client.get("/novo").text
    r = client.post("/novo", data={"name": "Teste", "source": "", "variant": "en"}, follow_redirects=False)
    assert r.status_code == 303
    assert "Etapa de teste" in client.get(r.headers["location"]).text


def test_without_demo_mode_a_film_is_required(client):
    assert client.post("/novo", data={"name": "Teste", "source": "", "variant": "en"}).status_code == 422


def test_serve_uses_loopback_and_opens_browser_on_request(monkeypatch):
    import uvicorn

    ran = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, host, port: ran.update(host=host, port=port))
    timers = []

    class FakeTimer:
        def __init__(self, interval, function, args=()):
            timers.append((interval, function, list(args)))

        def start(self):
            pass

    monkeypatch.setattr("threading.Timer", FakeTimer)
    assert main(["serve"]) == 0
    assert ran == {"host": "127.0.0.1", "port": 8765} and timers == []
    assert main(["serve", "--open"]) == 0
    assert timers == [(1.0, webbrowser.open, ["http://127.0.0.1:8765"])]


def test_unimplemented_steps_are_marked_so_the_live_script_leaves_them_alone(client, root, registry):
    register(StepSpec(name="extract", number=1, label="Extrair áudio", heavy=True, run=lambda *a: None))
    page = client.get(new_job(client, root)).text
    li_extract = page.split('data-step="extract"')[0].rsplit("<li", 1)[1]
    li_soon = page.split('data-step=""')[0].rsplit("<li", 1)[1]
    assert "step-soon" not in li_extract
    assert 'data-runnable="1"' in page.split('data-step="extract"')[1].split(">")[0]
    assert "step-soon" in li_soon and page.count("step-soon") == 3
    assert 'data-runnable="0"' in page.split('data-step=""')[1].split(">")[0]
