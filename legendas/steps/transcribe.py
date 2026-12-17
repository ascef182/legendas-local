"""Etapa 2: transcrever o áudio em partes (por padrão, só os trechos de fala, mais os trechos cantados). Cada parte é
gravada assim que termina, então uma etapa interrompida retoma da primeira parte que falta, e um "delírio" do modelo
nunca contamina o resto.

Os trechos cantados (achados pelo classificador de música) vão numa segunda passada, com partes próprias, porque o
detector de fala não enxerga canto; é só nelas que o idioma pode trocar para o inglês."""

import os
from collections.abc import Callable
from pathlib import Path

from legendas.asr.engine import Engine, MlxWhisperEngine, initial_prompt_for, model_path
from legendas.chunks import Chunk, build_silencedetect_command, parse_silencedetect, plan_chunks
from legendas.config import load_settings
from legendas.fsio import read_json, write_json_atomic
from legendas.jobs import Job
from legendas.media import run_capture
from legendas.music import MusicWindow, find_music_spans, load_music, pick_sung_language, plan_sung_chunks
from legendas.steps.base import Progress, StepError, StepSpec, publish_output
from legendas.suspect import find_suspect
from legendas.vad import SpeechSegment, detect_speech, load_speech, plan_speech_chunks
from legendas.transcript import (
    Flag,
    PartResult,
    Transcript,
    Word,
    flag_to_dict,
    merge_parts,
    offset_words,
    sanitize_words,
    save_transcript,
    word_to_dict,
)


def build_chunk_command(audio: Path, start: float, end: float, out: Path) -> list[str]:
    return [
        "ffmpeg", "-hide_banner", "-nostdin", "-y", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}",
        "-i", str(audio), "-c", "copy", str(out),
    ]


def _load_plan(parts_dir: Path, duration: float, mode: str) -> list[Chunk] | None:
    try:
        data = read_json(parts_dir / "plan.json")
        if abs(data["duration_s"] - duration) > 0.01 or data.get("mode", "silence") != mode:
            return None
        return [Chunk(c["index"], c["start"], c["end"]) for c in data["chunks"]]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _load_part(parts_dir: Path, chunk: Chunk, prefix: str = "part") -> PartResult | None:
    """A parte só vale se estiver completa e for exatamente a parte do plano atual."""
    try:
        data = read_json(parts_dir / f"{prefix}_{chunk.index:04d}.json")
        if data["complete"] is not True or (data["index"], data["start"], data["end"]) != (chunk.index, chunk.start, chunk.end):
            return None
        return PartResult(
            chunk.index, chunk.start, chunk.end, [Word(**w) for w in data["words"]], [Flag(**f) for f in data["flags"]]
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _transcribe_chunk(
    chunk: Chunk, audio: Path, parts_dir: Path, job: Job, engine: Engine, run_cmd: Callable[[list[str]], str],
    *, sung: bool = False,
) -> PartResult:
    prefix = "sung" if sung else "part"
    tmp = parts_dir / (f"tmp_sung_{chunk.index:04d}.wav" if sung else f"tmp_{chunk.index:04d}.wav")
    try:
        run_cmd(build_chunk_command(audio, chunk.start, chunk.end, tmp))
        language = job.language
        if sung and job.language != "en":  # canto: o inglês vale só se for claramente mais provável
            language = pick_sung_language(engine.language_probabilities(tmp, (job.language, "en")), job.language)
        # Sempre o mesmo prompt da variante (nunca o texto da parte anterior); em inglês não há prompt em português.
        prompt = initial_prompt_for(job.variant) if language == job.language else None
        relative = engine.transcribe(tmp, language, prompt)
    finally:
        tmp.unlink(missing_ok=True)
    words = offset_words(relative, chunk.start)
    part = PartResult(chunk.index, chunk.start, chunk.end, words, find_suspect(words, part=None if sung else chunk.index))
    write_json_atomic(
        parts_dir / f"{prefix}_{chunk.index:04d}.json",
        {
            "index": chunk.index,
            "start": chunk.start,
            "end": chunk.end,
            "complete": True,
            "language": language,
            "words": [word_to_dict(w) for w in part.words],
            "flags": [flag_to_dict(f) for f in part.flags],
        },
    )
    return part


NO_MUSIC_NOTE = " (sem o classificador de música: a letra cantada e o ♪ não foram marcados)"


def _plan_sung(
    job_dir: Path, parts_dir: Path, duration: float, use_music: bool, music_tagger: Callable[[Path], list[MusicWindow]] | None,
    progress: Progress,
) -> tuple[list[Chunk], str]:
    """Os pedaços cantados a transcrever e, se a música não pôde ser consultada, o aviso para a mensagem final."""
    if not use_music:
        return [], ""
    progress.report(0.0, "Procurando música no áudio...")
    try:
        windows = load_music(job_dir, music_tagger)
    except StepError:  # modelo ou pacote faltando: a fala continua sendo transcrita
        return [], NO_MUSIC_NOTE
    chunks = plan_sung_chunks(find_music_spans(windows), duration)
    wanted = [{"index": c.index, "start": c.start, "end": c.end} for c in chunks]
    try:
        saved = read_json(parts_dir / "sung_plan.json")
        same = saved["duration_s"] == duration and saved["chunks"] == wanted
    except (OSError, ValueError, KeyError, TypeError):
        same = False
    if not same:
        for old in parts_dir.glob("sung_[0-9]*.json"):  # partes de outro plano não valem mais
            old.unlink(missing_ok=True)
        write_json_atomic(parts_dir / "sung_plan.json", {"duration_s": duration, "chunks": wanted})
    return chunks, ""


def _inside(ranges: list[Chunk], middle: float) -> bool:
    return any(c.start <= middle < c.end for c in ranges)


def transcribe_step(
    job: Job,
    job_dir: Path,
    progress: Progress,
    *,
    engine: Engine | None = None,
    run_cmd: Callable[[list[str]], str] = run_capture,
    use_vad: bool | None = None,
    speech_detector: Callable[[Path], list[SpeechSegment]] | None = None,
    use_music: bool | None = None,
    music_tagger: Callable[[Path], list[MusicWindow]] | None = None,
) -> None:
    if use_music is None:  # padrão: marcar música; LEGENDAS_MUSIC=0 desliga
        use_music = os.environ.get("LEGENDAS_MUSIC", "1") != "0"
    if use_vad is None:  # padrão: só a fala; LEGENDAS_VAD=0 volta ao corte por silêncio
        use_vad = os.environ.get("LEGENDAS_VAD", "1") != "0"
    mode = "vad" if use_vad else "silence"
    duration = job.media.get("audio_s")
    if not duration:
        raise StepError("Falta a duração do áudio. Rode a etapa 1 de novo.")
    if engine is None:
        engine = MlxWhisperEngine(model_path(load_settings().models_dir))  # falha cedo se o modelo faltar

    audio = job_dir / "audio.wav"
    parts_dir = job_dir / "parts"
    parts_dir.mkdir(exist_ok=True)
    for pattern in ("*.part", "*.tmp", "tmp_*"):  # sobras de uma execução que foi morta
        for leftover in parts_dir.glob(pattern):
            leftover.unlink(missing_ok=True)

    chunks = _load_plan(parts_dir, duration, mode)
    if chunks is None:
        for old_part in parts_dir.glob("part_*.json"):  # partes de outro plano não valem mais
            old_part.unlink(missing_ok=True)
        if use_vad:
            progress.report(0.0, "Procurando a fala no áudio...")
            chunks = plan_speech_chunks(load_speech(job_dir, speech_detector or detect_speech), float(duration))
        else:
            progress.report(0.0, "Procurando os silêncios do áudio...")
            silences = parse_silencedetect(run_cmd(build_silencedetect_command(audio)), duration)
            chunks = plan_chunks(duration, silences)
        write_json_atomic(
            parts_dir / "plan.json",
            {
                "duration_s": duration,
                "mode": mode,
                "chunks": [{"index": c.index, "start": c.start, "end": c.end} for c in chunks],
            },
        )

    sung_chunks, music_note = _plan_sung(job_dir, parts_dir, float(duration), use_music, music_tagger, progress)

    parts: list[PartResult] = []
    sung_parts: list[PartResult] = []
    done_s = 0.0
    total_s = sum(c.end - c.start for c in chunks) + sum(c.end - c.start for c in sung_chunks) or 1.0
    for chunk in chunks:
        part = _load_part(parts_dir, chunk)
        if part is None:
            progress.report(done_s / total_s * 0.99, f"Transcrevendo a parte {chunk.index} de {len(chunks)}...")
            part = _transcribe_chunk(chunk, audio, parts_dir, job, engine, run_cmd)
        parts.append(part)
        done_s += chunk.end - chunk.start
    for chunk in sung_chunks:
        part = _load_part(parts_dir, chunk, "sung")
        if part is None:
            progress.report(done_s / total_s * 0.99, f"Transcrevendo o trecho cantado {chunk.index} de {len(sung_chunks)}...")
            part = _transcribe_chunk(chunk, audio, parts_dir, job, engine, run_cmd, sung=True)
        sung_parts.append(part)
        done_s += chunk.end - chunk.start

    progress.report(0.99, "Juntando as partes...")
    words, flags = merge_parts(parts)
    if sung_parts:  # dentro de um trecho cantado vale a letra cantada, não o que o detector de fala achou
        words = [w for w in words if not _inside(sung_chunks, (w.start + w.end) / 2)]
        flags = [f for f in flags if not _inside(sung_chunks, (f.start + f.end) / 2)]
        sung_words, sung_flags = merge_parts(sung_parts)
        words = sorted(words + sung_words, key=lambda w: (w.start, w.end))
        flags = sorted(flags + sung_flags, key=lambda f: (f.start, f.end))
    transcript = Transcript(job.language, job.variant, float(duration), sanitize_words(words), flags)
    tmp_output = job_dir / "transcricao.json.part"
    save_transcript(transcript, tmp_output)
    publish_output(progress.store, progress.job_id, tmp_output, "transcricao.json")
    message = "Nenhuma fala encontrada." if not transcript.words else f"{len(transcript.words)} palavras transcritas."
    progress.report(1.0, message + music_note)


SPEC = StepSpec(name="transcribe", number=2, label="Transcrever", heavy=True, run=transcribe_step, requires=("audio.wav",))
