"""Etapas do pipeline."""

import os

from legendas.steps.base import register


def load_builtin_steps() -> None:
    """Registra as etapas. A etapa `demo` só existe com LEGENDAS_DEMO=1."""
    from legendas.steps import assemble, extract, timecode, transcribe

    register(extract.SPEC)
    register(transcribe.SPEC)
    register(assemble.SPEC)
    register(timecode.SPEC)
    if os.environ.get("LEGENDAS_DEMO") == "1":
        from legendas.steps import demo

        register(demo.SPEC)
