"""Etapa 5: marcar o timecode do texto (legenda.txt, já revisado por Pam) e gerar o legenda.srt.

É outro processo: só roda se o cliente pedir timecode. Os tempos vêm da fala de verdade: as palavras do TXT são
alinhadas às da transcrição com tempo, e cada bloco leva o início da primeira e o fim da última palavra dele."""

from pathlib import Path

from legendas.fsio import write_json_atomic
from legendas.jobs import Job
from legendas.steps.base import Progress, StepError, StepSpec, publish_output
from legendas.subs.align import align_blocks
from legendas.subs.profiles import get_profile
from legendas.subs.srt import Cue, write_srt
from legendas.subs.timing import check_hard_rules, fix_timing
from legendas.subs.txt import parse_txt
from legendas.transcript import load_transcript


def timecode_step(job: Job, job_dir: Path, progress: Progress) -> None:
    try:
        blocks = parse_txt((job_dir / "legenda.txt").read_text(encoding="utf-8"))
    except OSError:
        raise StepError("Não consegui ler o legenda.txt. Rode a etapa 4 de novo.") from None
    try:
        transcript = load_transcript(job_dir / "transcricao.json")
    except (OSError, ValueError, KeyError, TypeError):
        raise StepError("Não consegui ler a transcrição. Rode a etapa 2 de novo.") from None

    progress.report(0.1, "Marcando o timecode...")
    try:
        timings = align_blocks(blocks, transcript.words)
    except ValueError:
        raise StepError("A transcrição não tem palavras para marcar o tempo.") from None

    cues = []
    for number, (lines, timing) in enumerate(zip(blocks, timings), start=1):
        interpolated = timing.total == 0 or timing.matched * 2 < timing.total  # quase nada do bloco veio da fala
        cues.append(Cue(number, timing.start, timing.end, lines, ["interpolated"] if interpolated else []))
    profile = get_profile(job.variant)
    cues = fix_timing(cues, profile, job.media.get("fps", 24.0))

    srt_part = job_dir / "legenda.srt.part"
    write_srt(cues, srt_part)
    publish_output(progress.store, progress.job_id, srt_part, "legenda.srt")

    report = {
        "cues": len(cues),
        "soft": {"cps": sum("cps" in c.flags for c in cues), "short": sum("short" in c.flags for c in cues)},
        "interpolated": sum("interpolated" in c.flags for c in cues),
        # Pam pode escrever linhas mais longas que o perfil: só contamos, não recusamos
        "rule_violations": len(check_hard_rules(cues, profile)),
    }
    report_part = job_dir / "legenda_srt_relatorio.json.part"
    write_json_atomic(report_part, report)
    publish_output(progress.store, progress.job_id, report_part, "legenda_srt_relatorio.json")
    progress.report(1.0, f"{len(cues)} legendas com timecode." if cues else "Nenhuma legenda: o texto está vazio.")


SPEC = StepSpec(
    name="timecode",
    number=5,
    label="Marcar timecode",
    heavy=False,
    run=timecode_step,
    requires=("legenda.txt", "transcricao.json"),
)
