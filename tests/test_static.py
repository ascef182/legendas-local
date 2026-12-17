import os
import stat
from pathlib import Path

from legendas.web.app import WEB_DIR as WEB

PROJECT = Path(__file__).resolve().parent.parent


def test_static_assets_served(client):
    assert client.get("/static/style.css").status_code == 200
    assert client.get("/static/app.js").status_code == 200


def test_pages_link_stylesheet_and_script(client):
    html = client.get("/").text
    assert "/static/style.css" in html and "/static/app.js" in html


def test_no_external_urls_in_ui_files():
    files = [*(WEB / "templates").rglob("*.html"), *(WEB / "static").rglob("*.*")]
    assert files
    for f in files:
        text = f.read_text()
        assert "http://" not in text and "https://" not in text, f  # nenhum CDN nem fonte externa


def test_no_opacity_based_text_dimming():
    assert "opacity" not in (WEB / "static" / "style.css").read_text()  # contraste vem de cores sólidas


def test_js_inserts_server_text_only_as_text():
    assert "innerHTML" not in (WEB / "static" / "app.js").read_text()  # mensagens podem trazer nomes de arquivo


def test_launcher_is_executable_and_starts_the_app():
    launcher = PROJECT / "Iniciar.command"
    assert launcher.stat().st_mode & stat.S_IXUSR
    text = launcher.read_text()
    assert 'cd "$(dirname "$0")"' in text and "uv run python -m legendas serve --open" in text


def test_js_only_updates_runnable_steps():
    # Regressão: o script já trocou "em breve" por "pendente" nas etapas que ainda não existem.
    assert "dataset.runnable" in (WEB / "static" / "app.js").read_text()


def test_watch_js_inserts_server_text_only_as_text():
    assert "innerHTML" not in (WEB / "static" / "watch.js").read_text()  # as falas vêm do arquivo de legenda
