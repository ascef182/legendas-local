"""Palavras que não devem terminar uma linha de legenda (a quebra ali separa palavras que andam juntas)."""

NO_END: dict[str, frozenset[str]] = {
    "pt": frozenset(
        # artigos
        "o a os as um uma uns umas "
        # preposições
        "de do da dos das em no na nos nas por pelo pela para com sem sobre ao aos à às "
        # conjunções, relativos e pronomes
        "e ou mas que se como quando me te lhe lhes meu teu seu minha tua sua".split()
    ),
    "en": frozenset("a an the of in on at to for with and or but that is are was were my your his her our their".split()),
}
