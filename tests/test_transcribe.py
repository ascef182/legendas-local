import json
import subprocess
from pathlib import Path

import pytest
from helpers import words

from legendas.asr.engine import MlxWhisperEngine, initial_prompt_for, model_path
from legendas.fsio import write_json_atomic
from legendas.music import MISSING_MUSIC_MODEL, MusicWindow
from legendas.steps import transcribe
from legendas.steps.base import Progress, StepError, get_spec, register, run_step
from legendas.steps.transcribe import build_chunk_command, transcribe_step
from legendas.transcript import Flag, Transcript, Word, load_transcript, save_transcript
from legendas.vad import SpeechSegment


class FakeEngine:
    """Devolve, em ordem, o resultado de cada chamada (uma lista de palavras ou uma exceção)."""

    def __init__(self, results, store=None, job_id=None):
        self.results, self.calls, self.store, self.job_id = results, [], store, job_id
        self.progress_seen = []

    def transcribe(self, audio_path, language, prompt):
        self.calls.append((Path(audio_path).name, language, prompt))
        if self.store:
            self.progress_seen.append(self.store.get(self.job_id).step("transcribe").progress)
        result = self.results[len(self.calls) - 1]
        if isinstance(result, Exception):
            raise result
        return result


class FakeFfmpeg:
    """Troca o ffmpeg: devolve o texto do silencedetect e cria o arquivo de cada corte (texto-isca)."""

    def __init__(self, silence_text=""):
        self.silence_text, self.commands = silence_text, []

    def __call__(self, cmd):
        self.commands.append(cmd)
        if any("silencedetect" in part for part in cmd):
            return self.silence_text
        Path(cmd[-1]).write_text("trecho-isca")
        return ""

    def silence_runs(self):
        return [c for c in self.commands if any("silencedetect" in p for p in c)]

    def cuts(self):
        return [c for c in self.commands if "-ss" in c]


def make_job(store, duration=600.0, variant="pt-PT"):
    job = store.create("t", None, variant)
    (store.job_dir(job.id) / "audio.wav").write_text("audio-isca")
    return store.update_job(job.id, media={"audio_s": duration})


def run(store, job, engine, ffmpeg=None):
    ffmpeg = ffmpeg or FakeFfmpeg()
    progress = Progress(store, job.id, "transcribe", min_interval=0)
    transcribe_step(store.get(job.id), store.job_dir(job.id), progress, engine=engine, run_cmd=ffmpeg, use_vad=False)
    return ffmpeg


def part_file(store, job, n):
    return store.job_dir(job.id) / "parts" / f"part_{n:04d}.json"


def test_chunk_command_is_exact():
    assert build_chunk_command(Path("/j/audio.wav"), 300.0, 610.5, Path("/j/parts/tmp_0002.wav")) == [
        "ffmpeg", "-hide_banner", "-nostdin", "-y", "-ss", "300.000", "-t", "310.500",
        "-i", "/j/audio.wav", "-c", "copy", "/j/parts/tmp_0002.wav",
    ]


def test_transcribes_all_parts_and_offsets_times(store):
    job = make_job(store)
    engine = FakeEngine([[Word("olá", 1.0, 1.3)], [Word("mundo", 0.5, 0.9)]])
    ffmpeg = run(store, job, engine)
    t = load_transcript(store.job_dir(job.id) / "transcricao.json")
    assert [(w.text, w.start) for w in t.words] == [("olá", 1.0), ("mundo", 300.5)]
    assert (t.language, t.variant, t.duration_s) == ("pt", "pt-PT", 600.0)
    cuts = [(c[c.index("-ss") + 1], c[c.index("-t") + 1]) for c in ffmpeg.cuts()]
    assert cuts == [("0.000", "300.000"), ("300.000", "300.000")]
    assert "transcricao.json" in store.get(job.id).outputs


def test_prompt_is_the_variant_prompt_for_every_part_never_previous_text(store):
    job = make_job(store)
    engine = FakeEngine([[Word("olá", 1.0, 1.3)], [Word("mundo", 0.5, 0.9)]])
    run(store, job, engine)
    assert [(lang, prompt) for _, lang, prompt in engine.calls] == [("pt", initial_prompt_for("pt-PT"))] * 2
    assert [name for name, _, _ in engine.calls] == ["tmp_0001.wav", "tmp_0002.wav"]


def test_english_job_uses_english_and_no_prompt(store):
    job = make_job(store, duration=100.0, variant="en")
    engine = FakeEngine([[Word("hello", 0.1, 0.4)]])
    run(store, job, engine)
    assert engine.calls == [("tmp_0001.wav", "en", None)]


def test_silence_cuts_are_used_and_the_plan_is_saved(store):
    job = make_job(store, duration=700.0)
    text = "[silencedetect @ 0x1] silence_start: 309\n[silencedetect @ 0x1] silence_end: 311 | silence_duration: 2\n"
    engine = FakeEngine([[Word("a", 1.0, 1.2)], [Word("b", 1.0, 1.2)], [Word("c", 1.0, 1.2)]])
    run(store, job, engine, FakeFfmpeg(text))
    plan = json.loads((store.job_dir(job.id) / "parts" / "plan.json").read_text())
    assert plan["duration_s"] == 700.0 and plan["chunks"][0] == {"index": 1, "start": 0.0, "end": 310.0}
    assert json.loads(part_file(store, job, 1).read_text())["end"] == 310.0


def test_flags_carry_part_index_and_absolute_times(store):
    job = make_job(store)
    engine = FakeEngine([[Word("olá", 1.0, 1.3)], words("sim sim sim sim", start=10.0)])
    run(store, job, engine)
    flags = load_transcript(store.job_dir(job.id) / "transcricao.json").flags
    assert [(f.kind, f.part) for f in flags] == [("repetition", 2)] and flags[0].start == 310.0


def test_words_are_sanitized_across_parts(store):
    job = make_job(store)
    engine = FakeEngine([[Word("a", 299.0, 300.4)], [Word("b", 0.1, 0.5)]])  # "a" invade a parte seguinte
    run(store, job, engine)
    a, b = load_transcript(store.job_dir(job.id) / "transcricao.json").words
    assert a.end <= b.start and b.start == pytest.approx(300.1)


def test_failure_in_a_part_keeps_finished_parts_and_cleans_temp_files(store):
    job = make_job(store)
    engine = FakeEngine([[Word("olá", 1.0, 1.3)], RuntimeError("quebrou")])
    with pytest.raises(RuntimeError):
        run(store, job, engine)
    parts = store.job_dir(job.id) / "parts"
    assert json.loads(part_file(store, job, 1).read_text())["complete"] is True
    assert not part_file(store, job, 2).exists() and list(parts.glob("tmp_*")) == []
    assert not (store.job_dir(job.id) / "transcricao.json").exists()


def test_resume_skips_complete_parts_and_reuses_the_plan(store):
    job = make_job(store)
    ffmpeg = FakeFfmpeg()
    with pytest.raises(RuntimeError):
        run(store, job, FakeEngine([[Word("olá", 1.0, 1.3)], RuntimeError("quebrou")]), ffmpeg)
    second = FakeEngine([[Word("mundo", 0.5, 0.9)]])
    run(store, job, second, ffmpeg)
    assert [name for name, _, _ in second.calls] == ["tmp_0002.wav"]  # só a parte que faltava
    assert len(ffmpeg.silence_runs()) == 1  # o plano gravado foi reaproveitado
    t = load_transcript(store.job_dir(job.id) / "transcricao.json")
    assert [(w.text, w.start) for w in t.words] == [("olá", 1.0), ("mundo", 300.5)]


def test_progress_starts_where_the_resume_left_off(store):
    job = make_job(store)
    with pytest.raises(RuntimeError):
        run(store, job, FakeEngine([[Word("olá", 1.0, 1.3)], RuntimeError("quebrou")]))
    second = FakeEngine([[Word("mundo", 0.5, 0.9)]], store, job.id)
    run(store, job, second)
    assert second.progress_seen == [pytest.approx(0.495, abs=0.01)]


def test_incomplete_part_and_leftovers_are_redone_and_removed(store):
    job = make_job(store)
    parts = store.job_dir(job.id) / "parts"
    parts.mkdir()
    write_json_atomic(part_file(store, job, 2), {"index": 2, "start": 300.0, "end": 600.0, "complete": False, "words": [], "flags": []})
    (parts / "part_0002.json.part").write_text("restos")
    (parts / "tmp_0002.wav").write_text("restos")
    engine = FakeEngine([[Word("olá", 1.0, 1.3)], [Word("mundo", 0.5, 0.9)]])
    run(store, job, engine)
    assert len(engine.calls) == 2
    assert json.loads(part_file(store, job, 2).read_text())["complete"] is True
    assert list(parts.glob("*.part")) == [] and list(parts.glob("tmp_*")) == []


def test_silent_audio_gives_empty_transcript_without_error(store):
    job = make_job(store)
    run(store, job, FakeEngine([[], []]))
    t = load_transcript(store.job_dir(job.id) / "transcricao.json")
    assert t.words == [] and t.flags == []
    assert store.get(job.id).step("transcribe").message == "Nenhuma fala encontrada."


def test_missing_audio_duration_is_a_clear_error(store):
    job = store.create("t", None, "pt-PT")
    (store.job_dir(job.id) / "audio.wav").write_text("audio-isca")
    with pytest.raises(StepError, match="duração do áudio"):
        run(store, job, FakeEngine([]))


def test_missing_model_fails_before_any_work(store, settings, monkeypatch):
    job = make_job(store)
    monkeypatch.setenv("LEGENDAS_ROOT", str(settings.root))  # sem pasta models/
    ffmpeg = FakeFfmpeg()
    progress = Progress(store, job.id, "transcribe", min_interval=0)
    with pytest.raises(StepError, match="Modelo não encontrado"):
        transcribe_step(store.get(job.id), store.job_dir(job.id), progress, run_cmd=ffmpeg)
    assert ffmpeg.commands == []


def test_transcribe_is_registered_as_a_heavy_step_that_needs_the_audio(registry):
    from legendas.steps import load_builtin_steps

    load_builtin_steps()
    spec = get_spec("transcribe")
    assert (spec.number, spec.label, spec.heavy, spec.requires) == (2, "Transcrever", True, ("audio.wav",))


# --- tela ---


def make_page_job(client, store, root, flags, n_words=3):
    (root / "a.mp4").write_text("filme-isca")
    client.post("/novo", data={"name": "X", "source": "a.mp4", "variant": "pt-PT"})
    t = Transcript("pt", "pt-PT", 600.0, [Word(f"w{i}", i, i + 0.5) for i in range(n_words)], flags)
    save_transcript(t, store.job_dir("x") / "transcricao.json")


def test_job_page_shows_flag_count_and_list(client, store, root):
    flags = [Flag("repetition", 10.0, 12.0, 1, "x"), Flag("long_word", 3725.0, 3731.0, 13, "y")]
    make_page_job(client, store, root, flags)
    page = client.get("/jobs/x").text
    assert "3 palavras · 2 trechos marcados para revisão" in page
    assert "repetição" in page and "00:00:10" in page and "00:00:12" in page
    assert "palavra esticada" in page and "01:02:05" in page


def test_job_page_singular_and_zero_flags(client, store, root):
    make_page_job(client, store, root, [Flag("fast_speech", 1.0, 2.0, 1, "x")], n_words=1)
    assert "1 palavra · 1 trecho marcado para revisão" in client.get("/jobs/x").text
    save_transcript(Transcript("pt", "pt-PT", 60.0, [], []), store.job_dir("x") / "transcricao.json")
    assert "0 palavras · 0 trechos marcados para revisão" in client.get("/jobs/x").text


def test_job_page_survives_an_unreadable_transcript(client, store, root):
    make_page_job(client, store, root, [])
    (store.job_dir("x") / "transcricao.json").write_text("{")
    r = client.get("/jobs/x")
    assert r.status_code == 200 and "Não consegui ler a transcrição." in r.text


@pytest.mark.film
def test_transcribe_first_part_of_real_audio(real_audio, store, settings, monkeypatch):
    model = model_path(Path(__file__).resolve().parent.parent / "models")
    if not model.exists():
        pytest.skip("modelo não baixado: uv run python -m legendas download-model")
    job = store.create("Teste real", None, "pt-PT")
    job_dir = store.job_dir(job.id)
    subprocess.run(  # só os primeiros 300 s do áudio real (vale para um .wav já extraído ou para o filme)
        ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-t", "300", "-i", str(real_audio), "-vn", "-ac", "1", "-ar", "16000", str(job_dir / "audio.wav")],
        check=True, capture_output=True,
    )
    store.update_job(job.id, media={"audio_s": 300.0})
    register(transcribe.SPEC)
    monkeypatch.setenv("LEGENDAS_ROOT", str(model.parent.parent))
    run_step(store, job.id, "transcribe")
    saved = store.get(job.id)
    assert saved.step("transcribe").status == "done", saved.step("transcribe").message
    ws = load_transcript(job_dir / "transcricao.json").words
    assert ws and all(a.start < b.start for a, b in zip(ws, ws[1:]))
    assert isinstance(MlxWhisperEngine, type)


# --- modo "só a fala" (detector de fala antes do Whisper) ---


class FakeDetector:
    def __init__(self, segments):
        self.segments, self.calls = segments, 0

    def __call__(self, audio):
        self.calls += 1
        return self.segments


def run_vad(store, job, engine, detector, ffmpeg=None):
    ffmpeg = ffmpeg or FakeFfmpeg()
    progress = Progress(store, job.id, "transcribe", min_interval=0)
    transcribe_step(
        store.get(job.id), store.job_dir(job.id), progress, engine=engine, run_cmd=ffmpeg, use_vad=True, speech_detector=detector
    )
    return ffmpeg


def cut_ranges(ffmpeg):
    return [(c[c.index("-ss") + 1], c[c.index("-t") + 1]) for c in ffmpeg.cuts()]


def test_vad_mode_transcribes_only_the_speech_chunks(store):
    job = make_job(store)
    engine = FakeEngine([[Word("olá", 1.0, 1.3)], [Word("mundo", 0.5, 0.9)]])
    ffmpeg = run_vad(store, job, engine, FakeDetector([SpeechSegment(10.0, 20.0), SpeechSegment(100.0, 110.0)]))
    assert cut_ranges(ffmpeg) == [("9.700", "10.600"), ("99.700", "10.600")]
    assert ffmpeg.silence_runs() == []  # nada de procurar silêncio
    t = load_transcript(store.job_dir(job.id) / "transcricao.json")
    assert [(w.text, round(w.start, 3)) for w in t.words] == [("olá", 10.7), ("mundo", 100.2)]
    plan = json.loads((store.job_dir(job.id) / "parts" / "plan.json").read_text())
    assert plan["mode"] == "vad" and (store.job_dir(job.id) / "fala.json").exists()


def test_vad_resume_reuses_the_plan_and_does_not_detect_again(store):
    job = make_job(store)
    detector = FakeDetector([SpeechSegment(10.0, 20.0), SpeechSegment(100.0, 110.0)])
    with pytest.raises(RuntimeError):
        run_vad(store, job, FakeEngine([[Word("olá", 1.0, 1.3)], RuntimeError("quebrou")]), detector)
    second = FakeEngine([[Word("mundo", 0.5, 0.9)]])
    run_vad(store, job, second, detector)
    assert [name for name, _, _ in second.calls] == ["tmp_0002.wav"] and detector.calls == 1


def test_no_speech_gives_an_empty_transcript_and_the_model_is_never_called(store):
    job = make_job(store)
    engine = FakeEngine([])
    run_vad(store, job, engine, FakeDetector([]))
    assert engine.calls == []
    assert load_transcript(store.job_dir(job.id) / "transcricao.json").words == []
    assert store.get(job.id).step("transcribe").message == "Nenhuma fala encontrada."


def test_switching_modes_discards_the_parts_of_the_other_plan(store):
    job = make_job(store)
    run(store, job, FakeEngine([[Word("a", 1.0, 1.3)], [Word("b", 0.5, 0.9)]]))  # modo silêncio: 2 partes
    parts = store.job_dir(job.id) / "parts"
    assert part_file(store, job, 2).exists()
    run_vad(store, job, FakeEngine([[Word("c", 1.0, 1.3)]]), FakeDetector([SpeechSegment(10.0, 20.0)]))
    assert not part_file(store, job, 2).exists()  # a parte velha não fica para trás
    assert json.loads(part_file(store, job, 1).read_text())["start"] == 9.7
    t = load_transcript(store.job_dir(job.id) / "transcricao.json")
    assert [w.text for w in t.words] == ["c"]


def test_progress_counts_only_the_speech_seconds(store):
    job = make_job(store)
    engine = FakeEngine([[Word("a", 0.1, 0.3)], [Word("b", 0.1, 0.3)]], store, job.id)
    run_vad(store, job, engine, FakeDetector([SpeechSegment(10.0, 20.0), SpeechSegment(100.0, 110.0)]))
    assert engine.progress_seen == [pytest.approx(0.0), pytest.approx(0.495, abs=0.01)]


def test_vad_is_the_default_and_a_missing_detector_is_a_clear_error(store, monkeypatch):
    import sys

    monkeypatch.delenv("LEGENDAS_VAD", raising=False)
    monkeypatch.setitem(sys.modules, "silero_vad", None)
    job = make_job(store)
    progress = Progress(store, job.id, "transcribe", min_interval=0)
    with pytest.raises(StepError, match="detector de fala não está instalado"):
        transcribe_step(store.get(job.id), store.job_dir(job.id), progress, engine=FakeEngine([]), run_cmd=FakeFfmpeg())


def test_env_can_turn_the_detector_off(store, monkeypatch):
    monkeypatch.setenv("LEGENDAS_VAD", "0")
    job = make_job(store)
    ffmpeg = FakeFfmpeg()
    progress = Progress(store, job.id, "transcribe", min_interval=0)
    transcribe_step(store.get(job.id), store.job_dir(job.id), progress, engine=FakeEngine([[], []]), run_cmd=ffmpeg)
    assert len(ffmpeg.silence_runs()) == 1


# --- trechos cantados: segunda passada, com idioma próprio ---


class LangEngine(FakeEngine):
    """FakeEngine que também diz a chance de cada idioma, na ordem dada (a última se repete)."""

    def __init__(self, results, probs, store=None, job_id=None):
        super().__init__(results, store, job_id)
        self.probs, self.lang_calls = probs, []

    def language_probabilities(self, audio_path, languages):
        self.lang_calls.append((Path(audio_path).name, tuple(languages)))
        return self.probs[min(len(self.lang_calls), len(self.probs)) - 1]


class FakeTagger:
    def __init__(self, windows):
        self.windows, self.calls = windows, 0

    def __call__(self, audio):
        self.calls += 1
        return self.windows


def sung(start, end):
    """Janelas de 10 s a cada 5 s com canto forte que cobrem de `start` a `end` (o trecho vale 2,5 s para dentro)."""
    return [MusicWindow(float(t), 0.0, 0.5, 0.9) for t in range(int(start - 2.5), int(end - 7.5) + 1, 5)]


def run_music(store, job, engine, tagger, detector=None, ffmpeg=None):
    ffmpeg = ffmpeg or FakeFfmpeg()
    progress = Progress(store, job.id, "transcribe", min_interval=0)
    transcribe_step(
        store.get(job.id), store.job_dir(job.id), progress, engine=engine, run_cmd=ffmpeg, use_vad=True,
        speech_detector=detector or FakeDetector([SpeechSegment(100.0, 110.0)]), use_music=True, music_tagger=tagger,
    )
    return ffmpeg


def test_sung_spans_are_transcribed_in_a_second_pass(store):
    job = make_job(store)
    engine = LangEngine([[Word("fala", 1.0, 1.3)], [Word("letra", 2.0, 2.4)]], [{"pt": 0.8, "en": 0.2}])
    ffmpeg = run_music(store, job, engine, FakeTagger(sung(22.5, 37.5)))
    assert cut_ranges(ffmpeg) == [("99.700", "10.600"), ("21.500", "17.000")]
    assert [(w.text, round(w.start, 3)) for w in load_transcript(store.job_dir(job.id) / "transcricao.json").words] == [
        ("letra", 23.5),
        ("fala", 100.7),
    ]
    assert (store.job_dir(job.id) / "parts" / "sung_0001.json").exists() and (store.job_dir(job.id) / "musica.json").exists()


def test_sung_language_is_picked_per_chunk(store):
    job = make_job(store)
    windows = sung(22.5, 37.5) + sung(222.5, 237.5)
    engine = LangEngine(
        [[Word("a", 1.0, 1.2)], [Word("b", 1.0, 1.2)], [Word("c", 1.0, 1.2)]],
        [{"pt": 0.9, "en": 0.1}, {"pt": 0.1, "en": 0.9}],
    )
    run_music(store, job, engine, FakeTagger(windows))
    assert [(call[1], call[2]) for call in engine.calls] == [
        ("pt", initial_prompt_for("pt-PT")),  # a fala
        ("pt", initial_prompt_for("pt-PT")),  # canto em português
        ("en", None),  # canto em inglês: sem o texto-guia em português
    ]
    assert [name for name, _ in engine.lang_calls] == ["tmp_sung_0001.wav", "tmp_sung_0002.wav"]
    assert all(languages == ("pt", "en") for _, languages in engine.lang_calls)


def test_speech_words_inside_sung_span_are_replaced(store):
    job = make_job(store)
    engine = LangEngine(
        [[Word("antes", 0.1, 0.3), Word("dentro", 3.0, 3.3)], [Word("cantada", 3.0, 3.4)]], [{"pt": 0.9, "en": 0.1}]
    )
    run_music(store, job, engine, FakeTagger(sung(22.5, 37.5)), detector=FakeDetector([SpeechSegment(20.0, 25.0)]))
    words_out = [w.text for w in load_transcript(store.job_dir(job.id) / "transcricao.json").words]
    assert words_out == ["antes", "cantada"]


def test_sung_parts_resume_without_redoing_speech(store):
    job = make_job(store)
    tagger = FakeTagger(sung(22.5, 37.5))
    detector = FakeDetector([SpeechSegment(100.0, 110.0)])
    first = LangEngine([[Word("fala", 1.0, 1.3)], RuntimeError("quebrou")], [{"pt": 0.9, "en": 0.1}])
    with pytest.raises(RuntimeError):
        run_music(store, job, first, tagger, detector)
    second = LangEngine([[Word("letra", 2.0, 2.4)]], [{"pt": 0.9, "en": 0.1}])
    run_music(store, job, second, tagger, detector)
    assert [name for name, _, _ in second.calls] == ["tmp_sung_0001.wav"]
    assert tagger.calls == 1 and detector.calls == 1


def test_changed_sung_plan_discards_old_sung_parts(store):
    job = make_job(store)
    engine = LangEngine([[Word("fala", 1.0, 1.3)], [Word("a", 1.0, 1.2)]], [{"pt": 0.9, "en": 0.1}])
    run_music(store, job, engine, FakeTagger(sung(22.5, 37.5)))
    parts = store.job_dir(job.id) / "parts"
    (store.job_dir(job.id) / "musica.json").unlink()
    again = LangEngine([[Word("b", 1.0, 1.2)]], [{"pt": 0.9, "en": 0.1}])
    run_music(store, job, again, FakeTagger(sung(222.5, 237.5)))
    assert json.loads((parts / "sung_0001.json").read_text())["start"] == 221.5
    assert len(again.calls) == 1  # só o trecho novo; a fala não foi refeita


def test_missing_music_model_still_transcribes_speech(store):
    job = make_job(store)

    def tagger(audio):
        from legendas.steps.base import StepError

        raise StepError(MISSING_MUSIC_MODEL)

    engine = LangEngine([[Word("fala", 1.0, 1.3)]], [{"pt": 0.9, "en": 0.1}])
    run_music(store, job, engine, tagger)
    assert [w.text for w in load_transcript(store.job_dir(job.id) / "transcricao.json").words] == ["fala"]
    assert "sem o classificador de música" in store.get(job.id).step("transcribe").message


def test_music_can_be_turned_off(store):
    job = make_job(store)
    tagger = FakeTagger(sung(22.5, 37.5))
    progress = Progress(store, job.id, "transcribe", min_interval=0)
    transcribe_step(
        store.get(job.id), store.job_dir(job.id), progress, engine=FakeEngine([[Word("fala", 1.0, 1.3)]]),
        run_cmd=FakeFfmpeg(), use_vad=True, speech_detector=FakeDetector([SpeechSegment(100.0, 110.0)]),
        use_music=False, music_tagger=tagger,
    )
    assert tagger.calls == 0 and "sem o classificador" not in store.get(job.id).step("transcribe").message


def test_progress_counts_both_passes(store):
    job = make_job(store)
    engine = LangEngine(
        [[Word("a", 0.1, 0.3)], [Word("b", 0.1, 0.3)]], [{"pt": 0.9, "en": 0.1}], store, job.id
    )
    run_music(store, job, engine, FakeTagger(sung(22.5, 37.5)))
    # fala: 10,6 s; canto: 17 s -> a segunda chamada começa depois dos 10,6 s de um total de 27,6 s
    assert engine.progress_seen == [pytest.approx(0.0), pytest.approx(10.6 / 27.6 * 0.99, abs=0.01)]
