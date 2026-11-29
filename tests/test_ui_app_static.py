import pytest

pytest.importorskip("starlette")
pytest.importorskip("httpx")

from starlette.testclient import TestClient  # noqa: E402

from folivox.ui import app as app_module  # noqa: E402
from folivox.ui.app import create_app  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FOLIVOX_CONFIG", str(tmp_path / "config.toml"))
    from folivox import config

    config.load.cache_clear()
    monkeypatch.setattr(app_module, "APP_STATIC", tmp_path / "app_static")
    c = TestClient(create_app(token="t0ken", port=8765, data_dir=tmp_path / "ui"), base_url="http://127.0.0.1:8765")
    c.get("/?token=t0ken")  # signs in: the cookie stays in the client
    yield c
    config.load.cache_clear()


def build(tmp_path):
    (tmp_path / "app_static" / "assets").mkdir(parents=True)
    (tmp_path / "app_static" / "index.html").write_text("<title>the new studio</title>", encoding="utf-8")
    (tmp_path / "app_static" / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")


def test_root_serves_built_app_when_present(client, tmp_path):
    build(tmp_path)
    r = client.get("/")
    assert r.status_code == 200 and "the new studio" in r.text
    js = client.get("/assets/app.js")
    assert js.status_code == 200 and js.text == "console.log(1)"
    classic = client.get("/classic").text
    assert "the new studio" not in classic  # the classic page stays at /classic
    assert '<a href="/" class="new-studio">← New studio</a>' in classic  # and leads back to the new one


def test_assets_never_leave_the_build_folder(client, tmp_path):
    build(tmp_path)
    (tmp_path / "app_static" / "secret.txt").write_text("no", encoding="utf-8")
    assert client.get("/assets/../secret.txt").status_code == 404
    assert client.get("/assets/%2e%2e/secret.txt").status_code == 404
    assert client.get("/assets/missing.js").status_code == 404


def test_assets_need_a_signed_in_person(tmp_path, monkeypatch):
    monkeypatch.setenv("FOLIVOX_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.setattr(app_module, "APP_STATIC", tmp_path / "app_static")
    build(tmp_path)
    anonymous = TestClient(create_app(token="t0ken", port=8765, data_dir=tmp_path / "ui"),
                           base_url="http://127.0.0.1:8765")
    assert anonymous.get("/assets/app.js").status_code == 401


def test_root_falls_back_without_build(client):
    r = client.get("/")
    assert r.status_code == 200 and "the new studio" not in r.text and "<html" in r.text
    assert client.get("/assets/app.js").status_code == 404
