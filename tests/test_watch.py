import pytest

from legendas.web.watch import Track, list_tracks

SRT = "1\r\n00:00:01,000 --> 00:00:02,500\r\nOlá\r\nmundo\r\n\r\n2\r\n00:01:00,000 --> 00:01:01,000\r\nTchau\r\n\r\n"


@pytest.fixture
def job_dir(client, store, root):
    (root / "a.mp4").write_text("filme-isca")
    client.post("/novo", data={"name": "X", "source": "a.mp4", "variant": "pt-PT"})
    return store.job_dir("x")


@pytest.fixture
def preview(job_dir):
    data = b"0123456789" * 100  # 1000 bytes de texto: isca de HTTP, não é vídeo
    (job_dir / "preview.mp4").write_bytes(data)
    return data


URL = "/jobs/x/media/preview.mp4"


def test_preview_range_request(client, preview):
    r = client.get(URL, headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and r.headers["content-range"] == "bytes 0-99/1000"
    assert len(r.content) == 100 and r.content == preview[:100] and r.headers["accept-ranges"] == "bytes"


def test_preview_open_ended_and_suffix_ranges(client, preview):
    r = client.get(URL, headers={"Range": "bytes=900-"})
    assert r.status_code == 206 and r.headers["content-range"] == "bytes 900-999/1000" and r.content == preview[900:]
    r = client.get(URL, headers={"Range": "bytes=-50"})
    assert r.status_code == 206 and r.headers["content-range"] == "bytes 950-999/1000" and r.content == preview[-50:]
    r = client.get(URL, headers={"Range": "bytes=990-5000"})
    assert r.status_code == 206 and r.headers["content-range"] == "bytes 990-999/1000"


def test_preview_range_past_the_end_is_416(client, preview):
    r = client.get(URL, headers={"Range": "bytes=2000-2100"})
    assert r.status_code == 416 and r.headers["content-range"] == "bytes */1000"


def test_preview_full_response_advertises_ranges(client, preview):
    r = client.get(URL)
    assert r.status_code == 200 and r.headers["accept-ranges"] == "bytes" and r.headers["content-length"] == "1000"
    assert r.headers["content-type"] == "video/mp4" and r.content == preview
    assert client.get(URL, headers={"Range": "isto-nao-e-uma-faixa"}).status_code == 200  # faixa inválida é ignorada


def test_preview_missing_or_unknown_job_is_404(client, job_dir):
    assert client.get(URL).status_code == 404
    assert client.get("/jobs/nada/media/preview.mp4").status_code == 404


def test_vtt_from_srt(client, job_dir):
    (job_dir / "legenda.srt").write_text(SRT, encoding="utf-8", newline="")
    r = client.get("/jobs/x/subs/original.vtt")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/vtt")
    assert r.text.startswith("WEBVTT\n\n") and "00:00:01.000 --> 00:00:02.500" in r.text and "Olá\nmundo" in r.text


def test_unknown_track_and_traversal_are_404(client, job_dir):
    (job_dir / "legenda.srt").write_text(SRT, encoding="utf-8", newline="")
    assert client.get("/jobs/x/subs/nada.vtt").status_code == 404
    assert client.get("/jobs/x/subs/..%2Fjob.vtt").status_code == 404
    assert client.get("/api/jobs/x/cues/nada.json").status_code == 404
    assert client.get("/jobs/nada/subs/original.vtt").status_code == 404


def test_list_tracks(tmp_path):
    for name in ("legenda.srt", "legenda_en.srt", "legenda_LSE.srt", "legenda_pt-BR.srt", "legenda.txt",
                 "legenda_relatorio.json", "legenda.anterior-20261108-120000.srt", "audio.wav"):
        (tmp_path / name).write_text("x")
    assert list_tracks(tmp_path) == [
        Track("original", "Original", "legenda.srt"),
        Track("en", "Inglês", "legenda_en.srt"),
        Track("pt-BR", "Português do Brasil", "legenda_pt-BR.srt"),
        Track("lse", "LSE", "legenda_LSE.srt"),  # a LSE vem por último
    ]


def test_list_tracks_of_an_empty_folder(tmp_path):
    assert list_tracks(tmp_path) == []


def test_cues_json(client, job_dir):
    (job_dir / "legenda.srt").write_text(SRT, encoding="utf-8", newline="")
    cues = client.get("/api/jobs/x/cues/original.json").json()
    assert cues == [
        {"start": 1.0, "end": 2.5, "text": "Olá\nmundo"},
        {"start": 60.0, "end": 61.0, "text": "Tchau"},
    ]


# --- a página "Assistir" ---


def make_ready(job_dir, with_audio=True, tracks=("legenda.srt",)):
    (job_dir / "preview.mp4").write_bytes(b"0123456789" * 100)
    for name in tracks:
        (job_dir / name).write_text(SRT, encoding="utf-8", newline="")
    if with_audio:
        (job_dir / "audio.wav").write_text("audio-isca")


def test_watch_page_has_video_one_track_per_subtitle_and_the_buttons(client, job_dir):
    make_ready(job_dir, tracks=("legenda.srt", "legenda_en.srt"))
    page = client.get("/jobs/x/assistir").text
    assert "<video" in page and 'src="/jobs/x/media/preview.mp4"' in page
    assert page.count("<track ") == 2 and 'data-track="original"' in page and 'data-track="en"' in page
    assert "Abrir no Subtitle Edit" in page and 'href="/jobs/x"' in page and 'data-job="x"' in page
    assert '<script type="module" src="/static/watch.js"></script>' in page


def test_watch_page_without_preview_explains(client, job_dir):
    page = client.get("/jobs/x/assistir").text
    assert "A cópia leve ainda não foi criada. Rode a etapa 1." in page and "<video" not in page


def test_watch_page_without_subtitles_still_plays_and_says_why_there_are_none(client, job_dir):
    make_ready(job_dir, tracks=())
    page = client.get("/jobs/x/assistir").text
    assert "<video" in page and "<track " not in page and "Ainda não há legenda com timecode. Rode a etapa 5." in page


def test_watch_page_has_the_waveform_canvases_only_with_audio(client, job_dir):
    make_ready(job_dir, with_audio=True)
    page = client.get("/jobs/x/assistir").text
    assert page.count("<canvas") == 2 and 'id="wave-all"' in page and 'id="wave-zoom"' in page
    (job_dir / "audio.wav").unlink()
    assert "<canvas" not in client.get("/jobs/x/assistir").text


def test_watch_page_of_an_unknown_job_is_404(client):
    assert client.get("/jobs/nada/assistir").status_code == 404


def test_job_page_enables_the_watch_button_only_when_ready(client, job_dir):
    page = client.get("/jobs/x").text
    assert 'href="/jobs/x/assistir"' not in page and "Assistir" in page and "disabled" in page
    make_ready(job_dir)
    assert 'href="/jobs/x/assistir"' in client.get("/jobs/x").text
