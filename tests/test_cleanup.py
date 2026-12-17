from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from legendas.cleanup import can_trash_original, dir_size, human_bytes, trash_original
from legendas.steps.base import StepError, ensure_free_space
from legendas.web.app import create_app

MEDIA_OK = {"duration_s": 100.0, "fps": 24.0, "audio_s": 100.0, "preview_s": 100.0}


def ready_job(store, root, **media):
    """Trabalho com original, áudio e cópia leve (arquivos de texto, nenhum é vídeo) e durações que batem."""
    (root / "a.mp4").write_text("filme-isca")
    job = store.create("X", str(root / "a.mp4"), "pt-PT")
    d = store.job_dir(job.id)
    (d / "audio.wav").write_text("a")
    (d / "preview.mp4").write_text("p")
    return store.update_job(job.id, media={**MEDIA_OK, **media})


def test_human_bytes():
    assert human_bytes(34_359_738_368) == "32,0 GB"
    assert human_bytes(1_572_864) == "1,5 MB"
    assert human_bytes(512) == "512 B" and human_bytes(2048) == "2,0 KB"


def test_dir_size_counts_nested_files(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.txt").write_bytes(b"123")
    (tmp_path / "sub" / "b.txt").write_bytes(b"12345")
    assert dir_size(tmp_path) == 8
    assert dir_size(tmp_path / "nao-existe") == 0


def test_ready_job_can_be_trashed(store, root):
    job = ready_job(store, root)
    assert can_trash_original(job, store.job_dir(job.id)) == (True, "")


def test_refuses_without_preview(store, root):
    job = ready_job(store, root)
    (store.job_dir(job.id) / "preview.mp4").unlink()
    assert can_trash_original(job, store.job_dir(job.id)) == (False, "Falta a cópia leve.")


def test_refuses_without_audio(store, root):
    job = ready_job(store, root)
    (store.job_dir(job.id) / "audio.wav").unlink()
    assert can_trash_original(job, store.job_dir(job.id)) == (False, "Falta o áudio.")


def test_refuses_when_original_is_gone(store, root):
    job = ready_job(store, root)
    (root / "a.mp4").unlink()
    assert can_trash_original(job, store.job_dir(job.id)) == (False, "O original já não está na pasta.")


def test_refuses_when_already_trashed(store, root):
    job = ready_job(store, root)
    job = store.update_job(job.id, source_trashed=True)
    assert can_trash_original(job, store.job_dir(job.id)) == (False, "O original já está na Lixeira.")


def test_refuses_job_without_film(store):
    job = store.create("sem", None, "en")
    assert can_trash_original(job, store.job_dir(job.id)) == (False, "Este trabalho não tem filme.")


def test_refuses_without_recorded_durations(store, root):
    job = ready_job(store, root)
    job = store.update_job(job.id, media={})
    ok, reason = can_trash_original(job, store.job_dir(job.id))
    assert not ok and "durações" in reason


def test_refuses_when_durations_do_not_match(store, root):
    job = ready_job(store, root, audio_s=100.5)
    ok, reason = can_trash_original(job, store.job_dir(job.id))
    assert not ok and "áudio" in reason


def test_trash_calls_trasher_once_with_source_and_records_it(store, root):
    job = ready_job(store, root)
    calls = []
    trash_original(store, job.id, trasher=calls.append)
    assert calls == [str(root / "a.mp4")]
    assert store.get(job.id).source_trashed is True


def test_trash_refuses_when_not_ready_and_does_not_touch_the_original(store, root):
    job = ready_job(store, root)
    (store.job_dir(job.id) / "preview.mp4").unlink()
    calls = []
    with pytest.raises(StepError, match="Falta a cópia leve."):
        trash_original(store, job.id, trasher=calls.append)
    assert calls == [] and (root / "a.mp4").exists() and store.get(job.id).source_trashed is False


def test_ensure_free_space_message_uses_human_sizes():
    with pytest.raises(StepError) as error:
        ensure_free_space(Path("."), 1 * 1024**3, free_bytes=lambda p: 5 * 1024**3)
    assert "livre 5,0 GB" in str(error.value) and "precisa de 1,0 GB" in str(error.value)


# --- tela ---


def job_url(job):
    return f"/jobs/{job.id}/original/trash"


def test_route_requires_confirm(client, store, root):
    job = ready_job(store, root)
    r = client.post(job_url(job))
    assert r.status_code == 400 and "Confirme" in r.text
    assert (root / "a.mp4").exists() and store.get(job.id).source_trashed is False


def test_route_trashes_with_confirm(settings, runner, registry, store, root):
    calls = []
    client = TestClient(create_app(settings, runner, trasher=calls.append))
    job = ready_job(store, root)
    r = client.post(job_url(job), data={"confirm": "sim"}, follow_redirects=False)
    assert r.status_code == 303 and calls == [str(root / "a.mp4")]
    assert "O original está na Lixeira." in client.get(f"/jobs/{job.id}").text


def test_route_reports_not_ready_with_422(client, store, root):
    job = ready_job(store, root)
    (store.job_dir(job.id) / "preview.mp4").unlink()
    r = client.post(job_url(job), data={"confirm": "sim"})
    assert r.status_code == 422 and "Falta a cópia leve." in r.text
    assert (root / "a.mp4").exists()


def test_page_shows_disk_and_disabled_button_with_reason(client, store, root):
    (root / "a.mp4").write_text("filme-isca")
    client.post("/novo", data={"name": "X", "source": "a.mp4", "variant": "pt-PT"})
    page = client.get("/jobs/x").text
    assert "Espaço livre:" in page and "Este trabalho:" in page and "Esvazie a Lixeira para liberar o espaço." in page
    assert '<button type="submit" disabled>Mover original para a Lixeira</button>' in page and "Falta o áudio." in page


def test_page_enables_button_when_ready(client, store, root):
    job = ready_job(store, root)
    page = client.get(f"/jobs/{job.id}").text
    assert "Mover original para a Lixeira" in page and '<button type="submit" disabled>Mover original' not in page
    assert 'name="confirm" value="sim"' in page
