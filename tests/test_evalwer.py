import pytest

from legendas.__main__ import main
from legendas.evalwer import normalize, transcript_text_between, word_error_rate
from legendas.transcript import Transcript, Word, save_transcript


def test_identical_is_zero():
    assert word_error_rate("a casa é azul", "a casa é azul") == 0.0


def test_one_substitution_in_ten():
    ref = "um dois três quatro cinco seis sete oito nove dez"
    hyp = "um dois três quatro cinco seis sete oito nove onze"
    assert word_error_rate(ref, hyp) == pytest.approx(0.1)


def test_deletion_counts():
    assert word_error_rate("a b c d", "a b c") == pytest.approx(0.25)


def test_insertion_counts():
    assert word_error_rate("a b", "a x b") == pytest.approx(0.5)


def test_rate_can_exceed_one():
    assert word_error_rate("a", "x y z") == pytest.approx(3.0)


def test_ignores_case_and_punctuation():
    assert word_error_rate("Olá, mundo!", "olá mundo") == 0.0


def test_keeps_accents():
    assert word_error_rate("ação", "acao") == 1.0


def test_hyphens_and_apostrophes_inside_words_stay():
    assert normalize("Diz-lhe que don't, ok?") == ["diz-lhe", "que", "don't", "ok"]
    assert normalize("don’t") == ["don't"]


def test_empty_reference_raises():
    with pytest.raises(ValueError, match="referência"):
        word_error_rate("... ,", "qualquer coisa")


def test_too_large_excerpt_is_refused():
    big = " ".join(["a"] * 5001)
    with pytest.raises(ValueError, match="grande demais"):
        word_error_rate(big, big)


def transcript():
    words = [Word(f"w{i}", float(i), i + 0.5) for i in range(10)]
    return Transcript("pt", "pt-PT", 10.0, words, [])


def test_text_between_selects_words_starting_inside_the_range():
    assert transcript_text_between(transcript(), 2.0, 5.0) == "w2 w3 w4"
    assert transcript_text_between(transcript(), 8.5, 100.0) == "w9"
    assert transcript_text_between(transcript(), 20.0, 30.0) == ""


def test_cli_prints_accuracy(tmp_path, capsys):
    ref = tmp_path / "ref.txt"
    ref.write_text("w0 w1 w2 w3 w4 w5 w6 w7 w8 errado", encoding="utf-8")
    save_transcript(transcript(), tmp_path / "transcricao.json")
    assert main(["wer", str(ref), str(tmp_path / "transcricao.json")]) == 0
    assert "Acerto: 90,0% (taxa de erro 10,0%)" in capsys.readouterr().out


def test_cli_respects_from_and_to(tmp_path, capsys):
    ref = tmp_path / "ref.txt"
    ref.write_text("w2 w3 w4", encoding="utf-8")
    save_transcript(transcript(), tmp_path / "transcricao.json")
    assert main(["wer", str(ref), str(tmp_path / "transcricao.json"), "--from", "2", "--to", "5"]) == 0
    assert "Acerto: 100,0% (taxa de erro 0,0%)" in capsys.readouterr().out


def test_cli_accuracy_never_goes_below_zero(tmp_path, capsys):
    ref = tmp_path / "ref.txt"
    ref.write_text("a", encoding="utf-8")
    save_transcript(transcript(), tmp_path / "transcricao.json")
    assert main(["wer", str(ref), str(tmp_path / "transcricao.json")]) == 0
    assert "Acerto: 0,0%" in capsys.readouterr().out


def test_cli_explains_an_empty_reference_and_a_missing_file(tmp_path, capsys):
    ref = tmp_path / "ref.txt"
    ref.write_text("...", encoding="utf-8")
    save_transcript(transcript(), tmp_path / "transcricao.json")
    assert main(["wer", str(ref), str(tmp_path / "transcricao.json")]) == 1
    assert "referência" in capsys.readouterr().err
    assert main(["wer", str(tmp_path / "nao-existe.txt"), str(tmp_path / "transcricao.json")]) == 1
    assert "Não consegui ler" in capsys.readouterr().err
