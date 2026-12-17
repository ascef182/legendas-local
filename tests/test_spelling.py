import csv
from pathlib import Path

from legendas.subs.spelling import DATA_FILE, adapt_spelling


def test_pt_pt_converts_brazilian_forms():
    assert adapt_spelling("O contato e a recepção", "pt-PT") == "O contacto e a receção"


def test_pt_br_converts_portuguese_forms():
    assert adapt_spelling("O contacto e a receção", "pt-BR") == "O contato e a recepção"


def test_case_is_preserved():
    assert adapt_spelling("Contato, CONTATOS", "pt-PT") == "Contacto, CONTACTOS"
    assert adapt_spelling("Género", "pt-BR") == "Gênero"


def test_whole_words_only():
    assert adapt_spelling("recontato", "pt-PT") == "recontato"
    assert adapt_spelling("contatos", "pt-PT") == "contactos"


def test_punctuation_and_hyphenated_clitics_are_kept():
    assert adapt_spelling("Vou contactar-te, ok? (contacto!)", "pt-BR") == "Vou contatar-te, ok? (contato!)"


def test_accents_follow_the_variant():
    assert adapt_spelling("económico e anónimo", "pt-BR") == "econômico e anônimo"
    assert adapt_spelling("econômico e anônimo", "pt-PT") == "económico e anónimo"


def test_ambiguous_words_untouched():
    assert adapt_spelling("fato facto", "pt-PT") == adapt_spelling("fato facto", "pt-BR") == "fato facto"


def test_english_and_unknown_variants_are_unchanged():
    assert adapt_spelling("contato", "en") == "contato"
    assert adapt_spelling("contato", "es") == "contato"


def test_already_correct_text_is_unchanged():
    assert adapt_spelling("O contacto e a receção", "pt-PT") == "O contacto e a receção"


def test_csv_is_clean():
    with open(DATA_FILE, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames == ["pt_pt", "pt_br"]
        rows = list(reader)
    assert len(rows) >= 29
    pt, br = [r["pt_pt"] for r in rows], [r["pt_br"] for r in rows]
    assert len(set(pt)) == len(pt) and len(set(br)) == len(br)  # sem repetição
    assert all(p == p.lower() and b == b.lower() for p, b in zip(pt, br))  # tudo minúsculo
    assert all(p and b and p != b for p, b in zip(pt, br))  # nenhum par vazio ou com os dois lados iguais
    assert not set(pt) & set(br)  # nenhuma palavra serve nas duas colunas (evita trocas em vaivém)


def test_data_file_lives_inside_the_package():
    assert Path(DATA_FILE).is_file() and Path(DATA_FILE).name == "orthography_pt.csv"
