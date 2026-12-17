"""Perfis de legenda por idioma: os limites que toda legenda deve respeitar.

Os números seguem os guias de estilo da Netflix (páginas "Portuguese Timed Text Style Guide" e
"Timed Text Style Guide: General Requirements", em backlothelp.netflix.com): no máximo 2 linhas,
42 caracteres por linha, duração de 5/6 s a 7 s, intervalo mínimo de 2 quadros e, para programas
adultos em português, 17 caracteres por segundo.

ATENÇÃO: a velocidade de leitura do `pt-BR` (17) e do `en` (20) ainda deve ser confirmada contra o guia
específico do cliente. Para mudar um limite, altere o valor aqui."""

from dataclasses import dataclass


@dataclass(frozen=True)
class StyleProfile:
    max_lines: int = 2
    max_chars_per_line: int = 42
    max_cps: float = 17.0  # caracteres por segundo
    min_duration: float = 5 / 6  # segundos
    max_duration: float = 7.0
    pause_split_s: float = 0.8  # uma pausa maior que isto separa legendas

    def min_gap(self, fps: float) -> float:
        """Intervalo mínimo entre legendas: 2 quadros, seja qual for a taxa de quadros."""
        return 2 / fps


PROFILES: dict[str, StyleProfile] = {
    "pt-PT": StyleProfile(max_cps=17.0),
    "pt-BR": StyleProfile(max_cps=17.0),
    "en": StyleProfile(max_cps=20.0),
}


def get_profile(variant: str) -> StyleProfile:
    return PROFILES[variant]
