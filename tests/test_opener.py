import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from legendas.opener import OpenResult, open_file, open_in_subtitle_edit
from legendas.web.app import create_app


class FakeRun:
    """Troca subprocess.run: guarda os comandos e devolve os códigos de saída combinados."""

    def __init__(self, *codes):
        self.codes, self.commands = list(codes), []

    def __call__(self, command, **kwargs):
        self.commands.append(command)
        return SimpleNamespace(returncode=self.codes.pop(0) if self.codes else 0)


def test_opens_with_subtitle_edit():
    run = FakeRun(0)
    assert open_in_subtitle_edit("/j/legenda.srt", run=run) == OpenResult(True, "")
    assert run.commands == [["open", "-a", "Subtitle Edit", "/j/legenda.srt"]]


def test_falls_back_to_finder_when_subtitle_edit_is_missing():
    run = FakeRun(1, 0)
    result = open_in_subtitle_edit("/j/legenda.srt", run=run)
    assert result == OpenResult(False, "Subtitle Edit não encontrado; mostrei o arquivo no Finder.")
    assert run.commands == [["open", "-a", "Subtitle Edit", "/j/legenda.srt"], ["open", "-R", "/j/legenda.srt"]]


def test_open_file_uses_the_default_program_and_falls_back_to_finder():
    run = FakeRun(0)
    assert open_file("/j/legenda.txt", run=run) == OpenResult(True, "") and run.commands == [["open", "/j/legenda.txt"]]
    run = FakeRun(1, 0)
    assert open_file("/j/legenda.txt", run=run) == OpenResult(False, "Não consegui abrir o arquivo; mostrei no Finder.")
    assert run.commands == [["open", "/j/legenda.txt"], ["open", "-R", "/j/legenda.txt"]]


# --- rotas e tela ---


@pytest.fixture
def calls():
    return []


@pytest.fixture
def opened_client(settings, runner, registry, calls):
    fake = SimpleNamespace(
        open_in_subtitle_edit=lambda path: calls.append(("subtitle-edit", path.name)) or OpenResult(True, ""),
        open_file=lambda path: calls.append(("file", path.name)) or OpenResult(True, ""),
    )
    return TestClient(create_app(settings, runner, opener=fake))


@pytest.fixture
def job_dir(opened_client, store, root):
    (root / "a.mp4").write_text("filme-isca")
    opened_client.post("/novo", data={"name": "X", "source": "a.mp4", "variant": "pt-PT"})
    return store.job_dir("x")


def test_route_opens_the_srt_in_subtitle_edit(opened_client, job_dir, calls):
    (job_dir / "legenda.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nOlá\n")
    r = opened_client.post("/jobs/x/open-subtitle-edit", data={"file": "legenda.srt"}, follow_redirects=False)
    assert r.status_code == 303 and calls == [("subtitle-edit", "legenda.srt")]


def test_route_opens_the_txt_with_the_default_program(opened_client, job_dir, calls):
    (job_dir / "legenda.txt").write_text("Olá\n")
    r = opened_client.post("/jobs/x/open-file", data={"file": "legenda.txt"}, follow_redirects=False)
    assert r.status_code == 303 and calls == [("file", "legenda.txt")]


@pytest.mark.parametrize("name", ["../../etc/passwd", "../job.json", "job.json", "legenda.txt", "legenda/../../x.srt", ""])
def test_subtitle_edit_route_rejects_anything_but_an_existing_legenda_srt(opened_client, job_dir, calls, name):
    (job_dir / "legenda.txt").write_text("Olá\n")
    assert opened_client.post("/jobs/x/open-subtitle-edit", data={"file": name}).status_code == 400
    assert calls == []


@pytest.mark.parametrize("name", ["../../etc/passwd", "job.json", "logs", "audio.wav", "legenda_relatorio.json", ""])
def test_open_file_route_rejects_anything_but_an_existing_legenda_txt_or_srt(opened_client, job_dir, calls, name):
    assert opened_client.post("/jobs/x/open-file", data={"file": name}).status_code == 400
    assert calls == []


def test_missing_file_is_a_400_not_a_crash(opened_client, job_dir, calls):
    assert opened_client.post("/jobs/x/open-subtitle-edit", data={"file": "legenda.srt"}).status_code == 400
    assert opened_client.post("/jobs/nada/open-file", data={"file": "legenda.txt"}).status_code == 404


def test_a_failed_open_shows_the_message_on_the_page(settings, runner, registry, store, root):
    fake = SimpleNamespace(
        open_in_subtitle_edit=lambda path: OpenResult(False, "Subtitle Edit não encontrado; mostrei o arquivo no Finder."),
        open_file=lambda path: OpenResult(True, ""),
    )
    client = TestClient(create_app(settings, runner, opener=fake))
    (root / "a.mp4").write_text("filme-isca")
    client.post("/novo", data={"name": "X", "source": "a.mp4", "variant": "pt-PT"})
    (store.job_dir("x") / "legenda.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nOlá\n")
    r = client.post("/jobs/x/open-subtitle-edit", data={"file": "legenda.srt"})
    assert r.status_code == 200 and "Subtitle Edit não encontrado; mostrei o arquivo no Finder." in r.text


def test_page_shows_each_file_and_its_report_only_when_it_exists(opened_client, job_dir):
    page = opened_client.get("/jobs/x").text
    assert "Abrir o TXT" not in page and "Abrir no Subtitle Edit" not in page
    (job_dir / "legenda.txt").write_text("Olá\n")
    (job_dir / "legenda_relatorio.json").write_text(json.dumps({"cues": 120, "too_long": 0, "clamped": 0}))
    page = opened_client.get("/jobs/x").text
    assert "Abrir o TXT" in page and "120 legendas" in page and "Abrir no Subtitle Edit" not in page
    (job_dir / "legenda.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nOlá\n")
    (job_dir / "legenda_srt_relatorio.json").write_text(
        json.dumps({"cues": 118, "soft": {"cps": 7, "short": 3}, "interpolated": 2, "rule_violations": 1})
    )
    page = opened_client.get("/jobs/x").text
    assert "Abrir no Subtitle Edit" in page
    assert "118 legendas · 7 com velocidade alta · 3 curtas demais · 2 com tempo estimado · 1 fora das regras de texto" in page


def test_page_survives_an_unreadable_report(opened_client, job_dir):
    (job_dir / "legenda.txt").write_text("Olá\n")
    (job_dir / "legenda_relatorio.json").write_text("{")
    r = opened_client.get("/jobs/x")
    assert r.status_code == 200 and "Abrir o TXT" in r.text
