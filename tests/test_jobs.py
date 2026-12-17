import fcntl
import threading

import pytest

from legendas.jobs import VARIANT_LABELS, VARIANTS, list_source_videos, slugify


def test_slugify():
    assert slugify("O Filme (2024) ção") == "o-filme-2024-cao"
    assert slugify("???") == "trabalho"


def test_variants_and_labels():
    assert VARIANTS == ("pt-PT", "pt-BR", "en")
    assert VARIANT_LABELS == {"pt-PT": "Português de Portugal", "pt-BR": "Português do Brasil", "en": "Inglês"}


def test_create_does_not_copy_or_touch_source(store, tmp_path):
    src = tmp_path / "O Filme (2024) ção.mp4"
    src.write_text("texto-isca")
    job = store.create("O Filme (2024) ção", str(src), "pt-PT")
    assert job.id == "o-filme-2024-cao"
    assert src.read_text() == "texto-isca" and job.source_path == str(src)
    assert sorted(p.name for p in store.job_dir(job.id).iterdir()) == ["job.json"]


def test_ids_are_unique(store):
    assert [store.create("x", None, "en").id, store.create("x", None, "en").id] == ["x", "x-2"]


def test_invalid_variant_rejected(store):
    with pytest.raises(ValueError):
        store.create("x", None, "es")


def test_language_follows_variant(store):
    assert store.create("a", None, "pt-PT").language == "pt"
    assert store.create("b", None, "pt-BR").language == "pt"
    assert store.create("c", None, "en").language == "en"


def test_step_defaults_to_pending(store):
    job = store.create("x", None, "en")
    assert job.step("extract").status == "pending" and job.step("extract").progress == 0.0


def test_update_step_roundtrip(store):
    store.create("x", None, "en")
    store.update_step("x", "extract", status="running", progress=0.5, message="meio")
    st = store.get("x").step("extract")
    assert (st.status, st.progress, st.message) == ("running", 0.5, "meio")


def test_update_step_rejects_unknown_status(store):
    store.create("x", None, "en")
    with pytest.raises(ValueError):
        store.update_step("x", "extract", status="exploded")


def test_update_job_sets_top_level_fields(store):
    store.create("x", None, "en")
    store.update_job("x", media={"duration_s": 12.5}, outputs={"legenda.srt": "abc"})
    job = store.get("x")
    assert job.media == {"duration_s": 12.5} and job.outputs == {"legenda.srt": "abc"}


def test_get_unknown_job_raises_keyerror(store):
    with pytest.raises(KeyError):
        store.get("nada")


def test_list_is_newest_first(store):
    store.create("a", None, "en")
    store.create("b", None, "en")
    assert [j.id for j in store.list()] == ["b", "a"]


def test_list_skips_corrupt_job_json(store):
    store.create("ok", None, "en")
    bad = store.jobs_dir / "bad"
    bad.mkdir()
    (bad / "job.json").write_text("{")
    assert [j.id for j in store.list()] == ["ok"]


def test_list_source_videos_only_root_level(tmp_path):
    (tmp_path / "a.mp4").write_text("x")
    (tmp_path / "B.MOV").write_text("x")
    (tmp_path / "notas.txt").write_text("x")
    (tmp_path / "trabalhos").mkdir()
    (tmp_path / "trabalhos" / "x.mp4").write_text("x")
    assert [p.name for p in list_source_videos(tmp_path)] == ["a.mp4", "B.MOV"]


def test_update_waits_for_the_job_lock(store):
    # O servidor e o processo da etapa escrevem no mesmo job.json: a leitura-alteração-gravação é travada.
    store.create("x", None, "en")
    with open(store.lock_path("x"), "a") as other_process:
        fcntl.flock(other_process, fcntl.LOCK_EX)
        t = threading.Thread(target=store.update_step, args=("x", "extract"), kwargs={"progress": 0.3})
        t.start()
        t.join(0.3)
        assert t.is_alive()
        fcntl.flock(other_process, fcntl.LOCK_UN)
    t.join(2)
    assert not t.is_alive() and store.get("x").step("extract").progress == 0.3
