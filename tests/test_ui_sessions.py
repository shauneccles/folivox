"""Who is asking: owner token and cookie, guests joined by invitation, and what a guest may reach."""
from __future__ import annotations

import hmac

import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")
from starlette.routing import Route  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from folivox.ui.app import LOGIN_PAGE, create_app  # noqa: E402
from folivox.ui.sessions import SESSION_TTL, Sessions  # noqa: E402

TOKEN = "network-token-0123456789"
BASE = "http://192.168.1.20:8765"
USED = "This invitation link has already been used, or it has expired."


def make(tmp_path):
    app = create_app(token=TOKEN, port=8765, data_dir=tmp_path / "ui", network=True)
    return app, TestClient(app, base_url=BASE, follow_redirects=False)


def fresh(app):
    return TestClient(app, base_url=BASE, follow_redirects=False)


def guest(tmp_path):
    """An app, a client signed in as a freshly invited guest, and the guest."""
    app, c = make(tmp_path)
    person, code = app.state.ui.people.invite("Ann")
    assert c.post(f"/join/{code}").status_code == 303
    return app, c, person


def test_owner_token_header_is_owner(tmp_path):
    _, c = make(tmp_path)
    me = c.get("/api/v2/me", headers={"X-Folivox-Token": TOKEN})
    assert (me.json()["id"], me.json()["name"], me.json()["role"]) == ("owner", "Owner", "owner")
    assert c.get("/api/v2/me").status_code == 401


def test_old_hmac_cookie_is_owner(tmp_path):
    _, c = make(tmp_path)
    old = hmac.new(TOKEN.encode(), b"folivox-ui-cookie", "sha256").hexdigest()  # what earlier versions set
    c.cookies.set("folivox_session_8765", old)
    assert c.get("/api/v2/me").json()["role"] == "owner"
    assert c.get("/api/voices").status_code == 200


def test_join_sets_cookie_once(tmp_path):
    app, c = make(tmp_path)
    person, code = app.state.ui.people.invite("Ann")
    page = c.get(f"/join/{code}")  # opening the link redeems nothing
    assert page.status_code == 200 and "You've been invited to the narration studio." in page.text
    assert f'action="/join/{code}"' in page.text and "Open the studio" in page.text
    assert "set-cookie" not in page.headers and c.get(f"/join/{code}").status_code == 200
    first = c.post(f"/join/{code}")
    assert first.status_code == 303 and first.headers["location"] == "/"
    cookie = first.headers["set-cookie"]
    assert "folivox_session_8765=" in cookie and f"Max-Age={SESSION_TTL}" in cookie
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie.replace("samesite", "SameSite")
    me = c.get("/api/v2/me").json()
    assert (me["id"], me["name"], me["role"]) == (person.id, "Ann", "guest")
    second = c.post(f"/join/{code}")  # signed in now: straight to the studio
    assert second.status_code == 303 and second.headers["location"] == "/" and "set-cookie" not in second.headers
    for page in (fresh(app).post(f"/join/{code}"), fresh(app).post("/join/not-a-code")):
        assert page.status_code == 410 and page.text.count(USED) == 1 and "Enter your access token." not in page.text


def test_a_reused_link_in_a_signed_in_browser_opens_the_studio(tmp_path):
    app, c, ann = guest(tmp_path)
    _, code = app.state.ui.people.invite("Bob")
    assert fresh(app).post(f"/join/{code}").status_code == 303  # Bob uses it elsewhere
    for r in (c.get(f"/join/{code}"), c.post(f"/join/{code}")):  # Ann's browser opens the spent link, presses it
        assert r.status_code == 303 and r.headers["location"] == "/" and "set-cookie" not in r.headers
    assert c.get("/api/v2/me").json()["id"] == ann.id


def test_a_fresh_link_in_a_browser_signed_in_as_someone_else_offers_a_choice(tmp_path):
    app, c, ann = guest(tmp_path)
    _, code = app.state.ui.people.invite("Bob")
    r = c.get(f"/join/{code}")
    assert r.status_code == 200 and "set-cookie" not in r.headers
    assert "You're signed in as Ann. Continue as Ann, or join as Bob?" in r.text
    assert '<a href="/">Continue as Ann</a>' in r.text
    assert f'action="/join/{code}"' in r.text and "<button>Join as Bob</button>" in r.text
    assert '<meta name="color-scheme" content="light dark">' in r.text.split("<body")[0]
    assert app.state.ui.people.valid(code)  # opening it spent nothing
    assert c.get("/api/v2/me").json()["id"] == ann.id


def test_the_choice_page_escapes_names_and_shows_the_owner_by_name(tmp_path):
    app, c = make(tmp_path)
    assert c.get(f"/?token={TOKEN}").status_code == 303
    _, code = app.state.ui.people.invite('<b>Bob & "Co"</b>')
    r = c.get(f"/join/{code}")
    assert r.status_code == 200 and "<b>Bob" not in r.text
    shown = "&lt;b&gt;Bob &amp; &quot;Co&quot;&lt;/b&gt;"
    assert f"You're signed in as Owner. Continue as Owner, or join as {shown}?" in r.text
    assert TOKEN not in r.text


def test_a_persons_own_fresh_link_in_their_signed_in_browser_opens_the_studio(tmp_path):
    app, c, ann = guest(tmp_path)
    code = app.state.ui.people.reissue(ann.id)
    for r in (c.get(f"/join/{code}"), c.post(f"/join/{code}")):
        assert r.status_code == 303 and r.headers["location"] == "/" and "set-cookie" not in r.headers
    assert app.state.ui.people.valid(code)  # still theirs to use in another browser


def test_joining_as_the_invited_person_switches_this_browser_only(tmp_path):
    app, c, ann = guest(tmp_path)
    bob, code = app.state.ui.people.invite("Bob")
    anns = c.cookies.get("folivox_session_8765")
    r = c.post(f"/join/{code}")
    assert r.status_code == 303 and r.headers["location"] == "/" and "folivox_session_8765=" in r.headers["set-cookie"]
    assert c.get("/api/v2/me").json()["id"] == bob.id
    assert not app.state.ui.people.valid(code)
    other = fresh(app)
    other.cookies.set("folivox_session_8765", anns)  # Ann's session was replaced here, not ended
    assert other.get("/api/v2/me").json()["id"] == ann.id


def test_the_owner_joining_as_a_guest_switches_this_browser(tmp_path):
    app, c = make(tmp_path)
    assert c.get(f"/?token={TOKEN}").status_code == 303
    ann, code = app.state.ui.people.invite("Ann")
    assert c.post(f"/join/{code}").status_code == 303
    assert c.get("/api/v2/me").json()["id"] == ann.id


def test_a_spent_link_says_so_and_asks_for_no_token(tmp_path):
    app, c = make(tmp_path)
    _, code = app.state.ui.people.invite("Ann")
    assert c.post(f"/join/{code}").status_code == 303
    for page in (fresh(app).get(f"/join/{code}"), fresh(app).post(f"/join/{code}")):
        assert page.status_code == 410 and USED in page.text and 'name="token"' not in page.text


def test_the_owner_opening_a_guests_link_keeps_it_unspent(tmp_path):
    app, c = make(tmp_path)
    assert c.get(f"/?token={TOKEN}").status_code == 303  # the owner's own browser
    _, code = app.state.ui.people.invite("Ann")
    r = c.get(f"/join/{code}")
    assert r.status_code == 200 and "Continue as Owner" in r.text
    assert c.get("/api/v2/me").json()["role"] == "owner"
    assert fresh(app).post(f"/join/{code}").status_code == 303  # the guest can still use it


def test_the_small_pages_follow_the_device_scheme(tmp_path):
    app, c = make(tmp_path)
    _, code = app.state.ui.people.invite("Ann")
    for page in (c.get(f"/join/{code}"), c.get("/"), c.get("/join/spent-or-unknown")):
        head = page.text.split("<body")[0]
        assert '<meta name="color-scheme" content="light dark">' in head and "http" not in head


def test_a_guest_following_a_link_from_another_site_stays_signed_in(tmp_path):
    _, c, _ = guest(tmp_path)  # a link to the studio, opened from a chat or an email: a top-level navigation
    r = c.get("/", headers={"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"})
    assert r.status_code == 200 and "Enter your access token." not in r.text
    assert c.get("/api/v2/me", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403  # never the API


def test_login_page_tells_a_guest_to_ask_for_a_new_link(tmp_path):
    _, c = make(tmp_path)
    page = c.get("/").text
    hint = "Have an invite? Ask the studio's owner for a new link."
    assert hint in page and page.index(hint) > page.index('name="token"')


def test_join_from_another_site_is_refused(tmp_path):
    app, c = make(tmp_path)
    _, code = app.state.ui.people.invite("Ann")
    r = c.post(f"/join/{code}", headers={"Origin": "http://evil.example"})
    assert r.status_code == 403 and "set-cookie" not in r.headers
    assert c.post(f"/join/{code}", headers={"Origin": BASE}).status_code == 303  # the code was not spent


def _classic_paths(app):
    paths = []
    for r in app.routes:
        if isinstance(r, Route) and r.path.startswith("/api/") and not r.path.startswith("/api/v2/") \
                and r.path != "/api/ping":
            path = r.path.replace("{n:int}", "1")
            while "{" in path:
                path = path[:path.index("{")] + "x" + path[path.index("}") + 1:]
            paths.append((sorted(r.methods)[0], path))
    return paths


def test_guest_refused_on_classic_api(tmp_path):
    app, c, _ = guest(tmp_path)
    paths = _classic_paths(app)
    assert len(paths) > 40  # the whole classic API, not an empty parametrization
    for method, path in paths:
        r = c.request(method, path)
        assert r.status_code == 403, (method, path)
        assert r.json() == {"error": "This part of the studio is for its owner"}
    assert c.get("/api/ping").status_code == 200
    assert c.get("/api/v2/me").status_code == 200


def test_guest_refused_on_classic_page(tmp_path):
    app, c, _ = guest(tmp_path)
    assert c.get("/classic").status_code == 403
    assert c.get("/classic").json() == {"error": "This part of the studio is for its owner"}  # a script's call
    page = c.get("/classic", headers={"Accept": "text/html,application/xhtml+xml"})  # a browser's navigation
    assert page.status_code == 403 and page.headers["content-type"].startswith("text/html")
    assert "This part of the studio is for its owner." in page.text and 'href="/"' in page.text
    assert c.get("/api/books", headers={"Accept": "text/html"}).json() == {
        "error": "This part of the studio is for its owner"}  # the API answers JSON whatever is asked
    owner = TestClient(app, base_url=BASE, follow_redirects=False, headers={"X-Folivox-Token": TOKEN})
    owner.cookies.set("folivox_session_8765", hmac.new(TOKEN.encode(), b"folivox-ui-cookie", "sha256").hexdigest())
    assert "<title>" in owner.get("/classic").text and owner.get("/classic").text == owner.get("/").text


def test_guest_root_is_placeholder(tmp_path):
    _, c, _ = guest(tmp_path)
    r = c.get("/")
    assert r.status_code == 200 and "Your studio is being set up." in r.text


def test_revoked_guest_cookie_is_401(tmp_path):
    app, c, person = guest(tmp_path)
    assert c.get("/api/v2/me").status_code == 200
    app.state.ui.people.revoke(person.id)
    assert c.get("/api/v2/me").status_code == 401  # revoked at once
    assert app.state.ui.sessions.end_all(person.id) == 1
    assert app.state.ui.sessions.end_all(person.id) == 0  # ended once
    assert c.get("/api/v2/me").status_code == 401


ENDED = "Your access to this studio has ended. Ask the studio's owner for a new link."


def test_a_revoked_guest_is_told_their_access_ended_not_asked_for_a_token(tmp_path):
    app, c, person = guest(tmp_path)
    owner = TestClient(app, base_url=BASE, follow_redirects=False, headers={"X-Folivox-Token": TOKEN})
    assert owner.delete(f"/api/v2/people/{person.id}").status_code == 200
    for path in ("/", "/classic"):
        page = c.get(path, headers={"Accept": "text/html"})
        assert ENDED in page.text and 'name="token"' not in page.text, path
    assert c.get("/api/v2/me").status_code == 401  # the API still says 401
    stranger = TestClient(app, base_url=BASE, follow_redirects=False)
    stranger.cookies.set("folivox_session_8765", "never-a-session")
    assert 'name="token"' in stranger.get("/").text and ENDED not in stranger.get("/").text
    _, other, _ = guest(tmp_path / "other")  # a guest still in: the studio, never the ended page
    assert ENDED not in other.get("/").text


def test_sessions_expire_and_persist(tmp_path):
    now = [1000.0]
    s = Sessions(tmp_path / "s.json", clock=lambda: now[0])
    sid = s.create("g-1")
    assert Sessions(tmp_path / "s.json", clock=lambda: now[0]).person(sid) == "g-1"
    assert s.person("nope") is None
    now[0] += SESSION_TTL + 1
    assert s.person(sid) is None
    assert s.end_all("g-1") == 1  # the expired record is cleared too


def test_throttle_keys_on_cf_connecting_ip(tmp_path):
    _, c = make(tmp_path)
    wrong = {"X-Folivox-Token": "wrong-" + "x" * 20, "CF-Connecting-IP": "1.1.1.1"}
    for _ in range(10):
        assert c.get("/api/v2/me", headers=wrong).status_code == 401
    right = {"X-Folivox-Token": TOKEN}
    assert c.get("/api/v2/me", headers={**right, "CF-Connecting-IP": "1.1.1.1"}).status_code == 429
    assert c.get("/api/v2/me", headers={**right, "CF-Connecting-IP": "2.2.2.2"}).status_code == 200


def test_many_clients_together_lock_everyone(tmp_path):
    _, c = make(tmp_path)
    for i in range(50):
        c.get("/api/v2/me", headers={"X-Folivox-Token": "wrong-" + "x" * 20, "CF-Connecting-IP": f"10.9.{i}.1"})
    assert c.get("/api/v2/me", headers={"X-Folivox-Token": TOKEN, "CF-Connecting-IP": "9.9.9.9"}
                 ).status_code == 429


def test_throttle_table_is_bounded_and_fast():
    import time

    from folivox.ui.app import _Throttle

    t = _Throttle()
    for _ in range(_Throttle.LIMIT):
        t.fail("locked-one")
    assert t.locked("locked-one")
    start = time.perf_counter()
    for i in range(20_000):
        t.all_misses.clear()  # keep the global ceiling out of this test
        t.fail(f"k{i}")
    assert time.perf_counter() - start < 1.0
    assert len(t.misses) <= _Throttle.KEEP and len(t.until) <= _Throttle.KEEP
    assert t.locked("locked-one")


def test_throttle_without_header_keys_on_the_peer(tmp_path):
    _, c = make(tmp_path)
    for _ in range(10):
        c.get("/api/v2/me", headers={"X-Folivox-Token": "wrong-" + "x" * 20})
    assert c.get("/api/v2/me", headers={"X-Folivox-Token": TOKEN}).status_code == 429


def test_guest_keeps_working_while_the_owner_token_is_locked(tmp_path):
    app, c, _ = guest(tmp_path)
    other = TestClient(app, base_url=BASE, follow_redirects=False)
    for _ in range(10):
        other.get("/api/v2/me", headers={"X-Folivox-Token": "wrong-" + "x" * 20})
    assert other.get("/api/v2/me", headers={"X-Folivox-Token": TOKEN}).status_code == 429
    assert c.get("/api/v2/me").status_code == 200


def test_login_page_has_no_env_name():
    assert "FOLIVOX_UI_TOKEN" not in LOGIN_PAGE
