from legendas.subs.linebreak import break_lines
from legendas.subs.rules import NO_END


def test_fits_in_one_line():
    assert break_lines("Eu não sabia que ele ia voltar tão cedo.", 42, "pt") == ["Eu não sabia que ele ia voltar tão cedo."]


def test_whitespace_is_normalized():
    assert break_lines("  Olá   mundo ", 42, "pt") == ["Olá mundo"]


def test_prefers_break_after_comma():
    text = "Eu não sabia que ele ia voltar tão cedo, mas ele voltou."
    assert break_lines(text, 42, "pt") == ["Eu não sabia que ele ia voltar tão cedo,", "mas ele voltou."]


def test_never_ends_first_line_with_article_or_preposition():
    lines = break_lines("Ele comprou o carro novo que viu ontem na loja do Pedro.", 42, "pt")
    assert lines is not None and lines[0].split()[-1].lower() not in NO_END["pt"]


def test_both_lines_within_limit_and_words_preserved():
    text = "Diz-lhe que eu vou chegar atrasado ao jantar de hoje à noite, sim?"
    lines = break_lines(text, 42, "pt")
    assert all(len(line) <= 42 for line in lines) and " ".join(lines).split() == text.split()


def test_hyphenated_words_stay_whole():
    lines = break_lines("Diz-lhe que eu vou chegar atrasado ao jantar de hoje à noite, sim?", 42, "pt")
    assert any(word == "Diz-lhe" for line in lines for word in line.split())


def test_bottom_line_is_longer_when_both_options_fit():
    lines = break_lines(" ".join(["aaaaa"] * 13), 42, "pt")  # 35 e 41 caracteres, ou 41 e 35
    assert [len(line) for line in lines] == [35, 41]


def test_returns_none_when_it_cannot_fit():
    assert break_lines(" ".join(["palavra"] * 12), 42, "pt") is None  # 95 caracteres, no máximo 5 palavras por linha


def test_single_token_longer_than_line_returns_none():
    assert break_lines("a" * 50, 42, "pt") is None


def test_english_rules_apply():
    lines = break_lines("We are going to the new market because we need milk", 42, "en")
    assert lines == ["We are going to the new", "market because we need milk"]
    assert lines[0].split()[-1] not in NO_END["en"]


def test_no_end_word_is_fine_when_followed_by_punctuation():
    # "que," termina com vírgula: a quebra ali é natural e não leva a penalidade
    lines = break_lines("Eu disse a ele tudo isso e mais um pouco, e depois ele foi embora sem dizer que, afinal, voltava.", 60, "pt")
    assert lines is not None and all(len(line) <= 60 for line in lines)


def test_unknown_language_still_breaks_without_penalties():
    lines = break_lines("Eu não sabia que ele ia voltar tão cedo, mas ele voltou.", 42, "xx")
    assert lines is not None and all(len(line) <= 42 for line in lines)


def test_no_end_sets_have_the_words_from_the_spec():
    assert {"o", "a", "de", "em", "que", "e", "à", "meu"} <= NO_END["pt"]
    assert {"the", "of", "to", "and", "is", "their"} <= NO_END["en"]
