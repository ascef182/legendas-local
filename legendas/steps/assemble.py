"""Etapa 4: montar as legendas em texto (legenda.txt, sem timecode) a partir da transcrição com tempo.

O .srt, com timecode, é outro processo (etapa 5, "Marcar timecode"), que só roda se o cliente pedir."""

from dataclasses import replace
from pathlib import Path

from legendas.fsio import write_json_atomic
from legendas.jobs import Job
from legendas.music import cached_music, find_music_spans, instrumental_pieces, plan_sung_chunks
from legendas.steps.base import Progress, StepError, StepSpec, publish_output
from legendas.subs.music_marks import NOTE, build_marked_cues
from legendas.subs.profiles import get_profile
from legendas.subs.segment import build_cues
from legendas.subs.spelling import adapt_spelling
from legendas.subs.timing import check_hard_rules
from legendas.subs.txt import write_txt
from legendas.transcript import load_transcript


def assemble_step(job: Job, job_dir: Path, progress: Progress) -> None:
    try:
        transcript = load_transcript(job_dir / "transcricao.json")
    except (OSError, ValueError, KeyError, TypeError):
        raise StepError("Não consegui ler a transcrição. Rode a etapa 2 de novo.") from None

    progress.report(0.1, "Montando as legendas...")
    profile = get_profile(job.variant)
    words = [replace(w, text=adapt_spelling(w.text, job.variant)) for w in transcript.words]
    windows = cached_music(job_dir)  # sem musica.json (música desligada ou ainda não classificada) não há ♪
    if windows is None:
        cues = build_cues(words, profile, job.language)  # os tempos servem para decidir os cortes; o TXT não os leva
        music_report = {}
    else:
        spans = find_music_spans(windows)
        sung_ranges = plan_sung_chunks(spans, transcript.duration_s)
        pieces = instrumental_pieces(spans, transcript.words)
        cues = build_marked_cues(words, sung_ranges, pieces, profile, job.language)
        music_report = {
            "sung_cues": sum(c.lines[0].startswith(f"{NOTE} ") and c.lines != [NOTE] for c in cues),
            "note_cues": sum(c.lines == [NOTE] for c in cues),
        }
    violations = check_hard_rules(cues, profile)
    if violations:  # nunca deveria acontecer: é defeito da ferramenta, não dado de Pam
        shown = "; ".join(f"legenda {v.index}: {v.rule} ({v.detail})" for v in violations[:5])
        raise StepError(f"Regras de legenda violadas: {shown}")

    txt_part = job_dir / "legenda.txt.part"
    write_txt(cues, txt_part)
    publish_output(progress.store, progress.job_id, txt_part, "legenda.txt")

    report = {
        "cues": len(cues),
        "too_long": sum("too_long" in c.flags for c in cues),
        "clamped": sum("duration_clamped" in c.flags for c in cues),
        **music_report,
    }
    report_part = job_dir / "legenda_relatorio.json.part"
    write_json_atomic(report_part, report)
    publish_output(progress.store, progress.job_id, report_part, "legenda_relatorio.json")
    progress.report(1.0, f"{len(cues)} legendas montadas." if cues else "Nenhuma legenda: a transcrição não tem fala.")


SPEC = StepSpec(
    name="assemble", number=4, label="Montar legendas", heavy=False, run=assemble_step, requires=("transcricao.json",)
)
