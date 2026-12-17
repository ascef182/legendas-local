"""Linha de comando: `python -m legendas <comando>`."""

import argparse
import sys
from pathlib import Path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="legendas", description="Ferramenta local de legendas")
    commands = parser.add_subparsers(dest="command")  # as tarefas seguintes acrescentam subcomandos aqui
    run_step = commands.add_parser("run-step", help="roda uma etapa de um trabalho (usado pelo app)")
    run_step.add_argument("job_dir")
    run_step.add_argument("step")
    serve = commands.add_parser("serve", help="abre o app no navegador (só neste computador)")
    serve.add_argument("--open", action="store_true", help="abre o navegador sozinho")
    commands.add_parser("download-model", help="baixa o modelo de transcrição (único uso da internet)")
    commands.add_parser("download-music-model", help="baixa o classificador de música (uns 330 MB, uma vez)")
    wer = commands.add_parser("wer", help="mede o acerto da transcrição contra um texto de referência")
    wer.add_argument("reference", help="arquivo .txt com o trecho escrito à mão")
    wer.add_argument("transcript", help="transcricao.json do trabalho")
    wer.add_argument("--from", dest="from_s", type=float, default=0.0, help="início do trecho, em segundos")
    wer.add_argument("--to", dest="to_s", type=float, default=None, help="fim do trecho, em segundos")
    return parser


def _wer(reference_path: str, transcript_path: str, from_s: float, to_s: float | None) -> int:
    from legendas.evalwer import transcript_text_between, word_error_rate
    from legendas.transcript import load_transcript

    try:
        reference = Path(reference_path).read_text(encoding="utf-8")
        transcript = load_transcript(Path(transcript_path))
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Não consegui ler os arquivos: {error}", file=sys.stderr)
        return 1
    hypothesis = transcript_text_between(transcript, from_s, to_s if to_s is not None else transcript.duration_s)
    try:
        rate = word_error_rate(reference, hypothesis)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1

    def percent(value: float) -> str:
        return f"{value:.1f}".replace(".", ",") + "%"

    print(f"Acerto: {percent(max(0.0, 100 - rate * 100))} (taxa de erro {percent(rate * 100)})")
    return 0


def _download_model() -> int:
    from legendas.asr import engine
    from legendas.config import load_settings

    try:
        path = engine.download_model(load_settings().models_dir)
    except ImportError:
        print("O pacote huggingface_hub não está instalado. Rode: uv sync --extra asr", file=sys.stderr)
        return 1
    print(f"Modelo pronto em: {path}")
    return 0


def _download_music_model() -> int:
    from legendas import music
    from legendas.config import load_settings

    try:
        path = music.download_music_model(load_settings().models_dir)
    except ImportError:
        print("O pacote huggingface_hub não está instalado. Rode: uv sync --extra asr", file=sys.stderr)
        return 1
    print(f"Modelo de música pronto em: {path}")
    return 0


def _serve(open_browser: bool) -> int:
    import threading
    import webbrowser

    import uvicorn

    from legendas.config import HOST, PORT
    from legendas.web.app import create_app

    if open_browser:
        threading.Timer(1.0, webbrowser.open, args=[f"http://{HOST}:{PORT}"]).start()
    uvicorn.run(create_app(), host=HOST, port=PORT)
    return 0


def _run_step(job_dir: str, step: str) -> int:
    from legendas.jobs import JobStore
    from legendas.steps import load_builtin_steps
    from legendas.steps.base import get_spec, run_step

    load_builtin_steps()
    try:
        get_spec(step)
    except KeyError:
        print(f"Etapa desconhecida: {step}", file=sys.stderr)
        return 2
    path = Path(job_dir).resolve()
    store = JobStore(path.parent)
    run_step(store, path.name, step)
    return 0 if store.get(path.name).step(step).status == "done" else 1


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_usage(sys.stderr)
        return 2
    if args.command == "run-step":
        return _run_step(args.job_dir, args.step)
    if args.command == "serve":
        return _serve(args.open)
    if args.command == "download-model":
        return _download_model()
    if args.command == "download-music-model":
        return _download_music_model()
    if args.command == "wer":
        return _wer(args.reference, args.transcript, args.from_s, args.to_s)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
