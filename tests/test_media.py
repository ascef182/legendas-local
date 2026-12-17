import json
import shutil
import sys

import pytest

from legendas.media import (
    MediaInfo,
    parse_ffprobe,
    parse_frame_rate,
    parse_progress_line,
    probe,
    run_capture,
    run_with_progress,
)
from legendas.steps.base import StepError

FFPROBE_JSON = json.dumps(
    {
        "streams": [
            {"codec_type": "video", "avg_frame_rate": "24000/1001", "r_frame_rate": "24000/1001", "disposition": {"attached_pic": 0}},
            {"codec_type": "audio"},
        ],
        "format": {"duration": "5963.412"},
    }
)


def test_parse_ffprobe_json():
    info = parse_ffprobe(FFPROBE_JSON)
    assert info.duration_s == pytest.approx(5963.412)
    assert info.fps == pytest.approx(23.976, abs=0.001)
    assert (info.has_audio, info.has_video) == (True, True)


def test_parse_ffprobe_without_audio():
    data = json.loads(FFPROBE_JSON)
    data["streams"] = data["streams"][:1]
    assert parse_ffprobe(json.dumps(data)).has_audio is False


def test_cover_art_is_not_a_video_stream():
    data = {"streams": [{"codec_type": "video", "disposition": {"attached_pic": 1}}, {"codec_type": "audio"}], "format": {"duration": "10"}}
    assert parse_ffprobe(json.dumps(data)).has_video is False


def test_fps_falls_back_to_r_frame_rate_then_to_24():
    video = {"codec_type": "video", "avg_frame_rate": "0/0", "r_frame_rate": "25/1"}
    assert parse_ffprobe(json.dumps({"streams": [video], "format": {"duration": "1"}})).fps == 25.0
    video["r_frame_rate"] = "0/0"
    assert parse_ffprobe(json.dumps({"streams": [video], "format": {"duration": "1"}})).fps == 24.0


@pytest.mark.parametrize("bad", ["{", json.dumps({"streams": [], "format": {}}), json.dumps({"streams": [], "format": {"duration": "0"}})])
def test_parse_ffprobe_rejects_unreadable_or_zero_duration(bad):
    with pytest.raises(StepError, match="Não consegui ler"):
        parse_ffprobe(bad)


def test_parse_frame_rate():
    assert parse_frame_rate("24000/1001") == pytest.approx(23.976, abs=0.001)
    assert parse_frame_rate("25") == 25.0
    for bad in ("0/0", "30/0", "abc", ""):
        assert parse_frame_rate(bad) == 24.0


def test_parse_progress_line():
    assert parse_progress_line("out_time_us=5000000") == 5.0
    assert parse_progress_line("out_time_ms=5000000") == 5.0
    assert parse_progress_line("out_time_us=N/A") is None
    assert parse_progress_line("progress=end") is None
    assert parse_progress_line("frame=12") is None


def test_run_with_progress_reports_fractions():
    fractions = []
    code = "print('out_time_us=2500000'); print('frame=3'); print('out_time_us=5000000'); print('progress=end')"
    run_with_progress([sys.executable, "-c", code], 5.0, fractions.append)
    assert fractions == [0.5, 1.0]


def test_run_with_progress_caps_fraction_at_one():
    fractions = []
    run_with_progress([sys.executable, "-c", "print('out_time_us=9000000')"], 5.0, fractions.append)
    assert fractions == [1.0]


def test_run_with_progress_failure_shows_the_tool_message():
    code = "import sys; sys.stderr.write('deu ruim\\n'); sys.exit(3)"
    with pytest.raises(StepError, match="deu ruim"):
        run_with_progress([sys.executable, "-c", code], 5.0, lambda f: None)


def test_run_with_progress_missing_program_is_a_clear_error():
    with pytest.raises(StepError, match="não encontrado"):
        run_with_progress(["programa-que-nao-existe-xyz"], 5.0, lambda f: None)


def test_run_capture_returns_stdout_and_stderr():
    out = run_capture([sys.executable, "-c", "import sys; print('a'); sys.stderr.write('b')"])
    assert "a" in out and "b" in out


def test_run_capture_failure_raises():
    with pytest.raises(StepError, match="falhou"):
        run_capture([sys.executable, "-c", "import sys; sys.exit(2)"])


@pytest.mark.skipif(shutil.which("ffprobe") is None, reason="precisa do ffprobe")
def test_probe_on_a_text_file_gives_a_clear_error(tmp_path):
    not_a_video = tmp_path / "x.mp4"
    not_a_video.write_text("isto não é um vídeo")
    with pytest.raises(StepError, match="Não consegui ler o arquivo"):
        probe(not_a_video)


def test_media_info_is_a_plain_value():
    assert MediaInfo(1.0, 24.0, True, True) == MediaInfo(duration_s=1.0, fps=24.0, has_audio=True, has_video=True)
