from legendas.__main__ import main


def test_main_without_command_shows_usage_and_returns_2(capsys):
    assert main([]) == 2
    assert "usage" in capsys.readouterr().err.lower()
