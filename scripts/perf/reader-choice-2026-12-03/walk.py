#!/usr/bin/env python3
"""walk.py BASE TOKEN_FILE OUT_DIR: the reader-choice guest walkthrough (2026-12-03) against a sandbox studio started by
sandbox.sh studio (DRY=1). Headless Chromium with --mute-audio; nothing is ever played: the page's own audio is watched
for play events, and none may happen. The owner invites two guests through the API: "Sandbox Guest" (VoxCPM2,
CosyVoice 3, Fish S2, Drama 3) "Online Guest" (CosyVoice 3 and the dry online reader) and "Starts Online" (the dry online reader first, then
CosyVoice 3 and VoxCPM2). Screenshots and walk.json
(what each step saw) go to OUT_DIR.
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

base, token, out = sys.argv[1].rstrip("/"), Path(sys.argv[2]).read_text().strip(), Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
HERE = Path(__file__).resolve().parent
BOOK = HERE / "inputs/names-book.txt"
PRONOUNCE = (HERE / "inputs/names-book.pronounce.txt").read_text()
NAMES = ("VoxCPM", "CosyVoice", "Fish S2", "S2 Pro", "Drama 3", "OpenAI")
log = {"steps": []}
t0 = time.time()


def note(step, **kw):
    kw = {"step": step, "t": round(time.time() - t0, 1), **kw}
    log["steps"].append(kw)
    print(json.dumps(kw, ensure_ascii=False)[:400], flush=True)
    (out / "walk.json").write_text(json.dumps(log, indent=1, ensure_ascii=False))


def owner(method, path, body=None):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"X-Folivox-Token": token, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"null")


def wait_up():
    for _ in range(120):
        try:
            owner("GET", "/api/v2/people")
            return
        except Exception:  # noqa: BLE001
            time.sleep(1)
    raise SystemExit("studio never answered")


WATCH = """
window.__plays = [];
document.addEventListener('play', (e) => window.__plays.push(e.target.currentSrc || e.target.src), true);
"""


def shown_text(page):
    """The page's text outside every <details> (what a guest reads without opening Details)."""
    return page.evaluate("""() => { const c = document.body.cloneNode(true);
        c.querySelectorAll('details, script, style').forEach((d) => d.remove()); return c.innerText; }""")


def names_outside(page):
    text = shown_text(page)
    return [n for n in NAMES if n in text]


def shot(page, name):
    page.screenshot(path=str(out / name), full_page=True)


def plays(page):
    return page.evaluate("window.__plays")


def guest_join(browser, link):
    ctx = browser.new_context(viewport={"width": 1100, "height": 900})
    ctx.add_init_script(WATCH)
    page = ctx.new_page()
    page.goto(link)
    page.locator("form button, form [type=submit]").first.click()
    page.wait_for_load_state("networkidle")
    return page


def open_book(page):
    page.wait_for_selector("input[type=file][accept*='.txt']", state="attached", timeout=30000)
    page.locator("input[type=file][accept*='.txt']").first.set_input_files(str(BOOK))
    bid = None
    for _ in range(120):
        books = page.evaluate("() => fetch('/api/v2/books').then((r) => r.json())")["books"]
        if books:
            bid = books[0]["book_id"]
            break
        time.sleep(0.5)
    if bid is None:
        shot(page, "upload-failed.png")
        raise SystemExit("the book never arrived")
    page.evaluate("([b, t]) => fetch('/api/v2/books/' + b + '/pronounce', {method: 'PUT', headers: {'Content-Type': "
                  "'application/json'}, body: JSON.stringify({text: t})}).then((r) => r.status)", [bid, PRONOUNCE])
    return bid


def panel_state(page):
    return page.evaluate("""() => { const p = document.querySelector('section[aria-label="Readers to compare"]');
        if (!p) return null;
        return { status: p.querySelector('[role=status]')?.innerText ?? '',
                 cards: [...p.querySelectorAll('li')].map((li) => li.innerText.replace(/\\s+/g, ' ').trim()) }; }""")


def watch_panel(page, until, limit=240):
    """Polls the open panel every 0.25 s until until(state) or limit seconds: the cards as they appear."""
    seen, end = [], time.time() + limit
    while time.time() < end:
        s = panel_state(page)
        if s and (not seen or seen[-1]["state"] != s):
            seen.append({"t": round(time.time() - t0, 1), "state": s})
        if s and until(s):
            break
        time.sleep(0.25)
    return seen


with sync_playwright() as p:
    wait_up()
    note("studio up")
    sandbox = owner("POST", "/api/v2/people", {"name": "Sandbox Guest"})
    owner("PATCH", f"/api/v2/people/{sandbox['person']['id']}",
          {"engines": ["voxcpm2", "cosyvoice3", "fish-s2", "fish-drama3"], "default_engine": "voxcpm2"})
    online = owner("POST", "/api/v2/people", {"name": "Online Guest"})
    owner("PATCH", f"/api/v2/people/{online['person']['id']}",
          {"engines": ["cosyvoice3", "openai"], "default_engine": "cosyvoice3", "allowance_usd": 5.0})
    started = owner("POST", "/api/v2/people", {"name": "Starts Online"})
    owner("PATCH", f"/api/v2/people/{started['person']['id']}",
          {"engines": ["openai", "cosyvoice3", "voxcpm2"], "default_engine": "openai", "allowance_usd": 5.0})
    note("guests invited", order=owner("GET", "/api/v2/readers/order"))
    browser = p.chromium.launch(args=["--mute-audio", "--autoplay-policy=user-gesture-required"])

    # ---- the owner's pages: the studio keeps its reader picker with the model names; People has the order ----------
    octx = browser.new_context(viewport={"width": 1100, "height": 900}, extra_http_headers={"X-Folivox-Token": token})
    opage = octx.new_page()
    opage.goto(base + "/")
    opage.locator("input").first.fill(token)  # the owner signs in with the studio's token, as in a browser
    opage.get_by_role("button", name="Open the studio").click()
    opage.wait_for_load_state("networkidle")
    opage.wait_for_function("() => !document.body.innerText.includes('Enter your access token')", timeout=30000)
    time.sleep(1)
    shot(opage, "10-owner-studio.png")
    note("owner studio", reader_select=opage.get_by_role("combobox", name="Reader").count(),
         names=[n for n in NAMES if n in opage.inner_text("body")])
    opage.goto(base + "/#/people")
    opage.wait_for_load_state("networkidle")
    time.sleep(1)
    shot(opage, "11-owner-people.png")
    note("owner people", text=opage.inner_text("body")[:1500])
    octx.close()

    # ---- Sandbox Guest: the pick and its line ------------------------------------------------------------------------
    page = guest_join(browser, sandbox["link"])
    bid = open_book(page)
    page.wait_for_function("() => document.body.innerText.includes('Picked for you')", timeout=30000)
    time.sleep(1)
    shot(page, "01-pick-and-line.png")
    note("pick", book=bid, names_outside=names_outside(page),
         line=[t.strip() for t in shown_text(page).splitlines() if t.strip().startswith(("Reader:", "Picked for you"))],
         reader_select=page.get_by_role("combobox", name="Reader").count())

    # ---- Try another reader: no autoplay, the cards in turn ------------------------------------------------------------
    page.get_by_role("button", name="Try another reader").click()
    time.sleep(1.5)
    shot(page, "02-cards-in-turn.png")
    seen = watch_panel(page, lambda s: s["status"].startswith(("All ready", "2 of", "3 of", "1 of")) and "ready" in s["status"])
    shot(page, "03-cards-ready.png")
    note("try another reader", timeline=seen, plays=plays(page), names_outside=names_outside(page))

    # ---- cached on reopen: closed and opened again, then a new page ----------------------------------------------------
    page.get_by_role("button", name="Close", exact=True).click()
    page.get_by_role("button", name="Try another reader").click()
    time.sleep(0.3)
    shot(page, "04-reopened.png")
    note("reopened", state=panel_state(page))
    page.reload()
    page.wait_for_function("() => document.body.innerText.includes('Picked for you')", timeout=30000)
    page.get_by_role("button", name="Try another reader").click()
    seen = watch_panel(page, lambda s: "ready" in s["status"], limit=30)
    shot(page, "05-new-page-cached.png")
    note("new page", timeline=seen, plays=plays(page))

    # ---- Drama 3's card: its licence step ------------------------------------------------------------------------------
    drama = page.locator('section[aria-label="Readers to compare"] li', has_text="Most expressive")
    drama.get_by_role("button", name="Read the terms").click()
    page.wait_for_selector("[role=dialog]", timeout=30000)
    time.sleep(1)
    shot(page, "06-drama3-terms.png")
    dialog = page.locator("[role=dialog]").last.inner_text()
    note("drama 3 terms", dialog=dialog[:600])
    page.keyboard.press("Escape")
    time.sleep(0.5)
    page.get_by_role("button", name="Close", exact=True).click()

    # ---- the book with the studio's pick: the names line through QA ------------------------------------------------------
    folded = page.get_by_role("button", name=__import__("re").compile("^Make it"))
    if folded.count():
        folded.first.click()
    page.get_by_role("button", name="Make the audiobook").click()
    time.sleep(2)
    shot(page, "07-making.png")
    jobs = None
    for _ in range(240):  # the job's own state, as the page's list reads it
        jobs = page.evaluate("() => fetch('/api/v2/jobs').then((r) => r.json())")
        rows = jobs if isinstance(jobs, list) else jobs.get("jobs", jobs.get("entries", []))
        if any(isinstance(j, dict) and j.get("state") in ("done", "failed", "cancelled") for j in rows):
            break
        time.sleep(1)
    time.sleep(3)
    shot(page, "08-ready.png")
    note("made", jobs=jobs, names_outside=names_outside(page), plays=plays(page))
    summary = page.get_by_role("button", name=__import__("re").compile("^Voice:"))
    if summary.count():
        note("folded voice summary", text=summary.first.inner_text())
    page.context.close()

    # ---- Online Guest: the online reader as a card with its cost ------------------------------------------------------
    page = guest_join(browser, online["link"])
    open_book(page)
    page.wait_for_function("() => document.body.innerText.includes('Reader:')", timeout=30000)
    time.sleep(2)
    shot(page, "20-online-guest-pick.png")
    note("online guest pick", names_outside=names_outside(page),
         line=[t.strip() for t in shown_text(page).splitlines() if t.strip().startswith(("Reader:", "Picked for you"))],
         reader_select=page.get_by_role("combobox", name="Reader").count())
    page.get_by_role("button", name="Try another reader").click()
    seen = watch_panel(page, lambda s: "ready" in s["status"], limit=120)
    shot(page, "21-online-card.png")
    note("online cards", timeline=seen, names_outside=names_outside(page), plays=plays(page))
    card = page.locator('section[aria-label="Readers to compare"] li', has_text="Online, costs money")
    card.get_by_role("button", name=__import__("re").compile("^Hear a sample")).click()
    seen = watch_panel(page, lambda s: s["status"].startswith("All ready"), limit=60)
    shot(page, "22-online-sample.png")
    note("online sample", timeline=seen, plays=plays(page), names_outside=names_outside(page))
    page.context.close()

    # ---- Starts Online: a guest whose start reader is online still gets the free pick ---------------------------------
    page = guest_join(browser, started["link"])
    open_book(page)
    page.wait_for_function("() => document.body.innerText.includes('Picked for you')", timeout=60000)
    time.sleep(1)
    shot(page, "30-starts-online-pick.png")
    note("starts online", names_outside=names_outside(page),
         line=[t.strip() for t in shown_text(page).splitlines() if t.strip().startswith(("Reader:", "Picked for you"))],
         try_another=page.get_by_role("button", name="Try another reader").count(), plays=plays(page))
    browser.close()
note("done")
