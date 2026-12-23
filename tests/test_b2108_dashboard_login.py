"""B-2108: the 6-digit Authenticator login in front of every dashboard page and endpoint."""
import base64
import glob
import re

import pyotp
import pytest
import yaml
from fastapi.testclient import TestClient

import dashboard_login as dl
import main

KEY = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
TOKEN = "tok-for-test"
HTML = {"accept": "text/html"}


@pytest.fixture
def web(monkeypatch):
    clock = {"t": 1_800_000_000.0}
    monkeypatch.setenv("DASHBOARD_TOTP_SECRET", KEY)
    monkeypatch.setenv("KOTAK_NEO_API_TOKEN", TOKEN)
    monkeypatch.setattr(dl.time, "time", lambda: clock["t"])
    dl.reset_state()
    # not a context manager: startup (scheduler, restores) must not run here
    yield TestClient(main.app, base_url="https://bot.test", follow_redirects=False), clock
    dl.reset_state()


def code(t, off=0):
    return pyotp.TOTP(KEY).at(int(t) + off)


def bad(t):
    good = {code(t, o) for o in (-30, 0, 30)}
    return next(c for c in ("000000", "111111", "222222", "333333") if c not in good)


def login(c, value, ip="1.1.1.1"):
    return c.post("/login", json={"code": value}, headers={"cf-connecting-ip": ip})


def test_every_route_is_closed_without_a_session(web):
    c, _ = web
    seen = 0
    for r in main.app.routes:
        path = re.sub(r"\{[^}]*\}", "x", getattr(r, "path", ""))
        for m in (getattr(r, "methods", None) or {"GET"}) - {"HEAD", "OPTIONS"}:
            if path in dl.OPEN_PATHS:
                continue
            assert c.request(m, path).status_code == 401, (m, path)
            seen += 1
    assert seen > 120
    assert c.get("/static/trade-view.html").status_code == 401
    assert c.get("/health/").status_code == 401 and c.get("//health").status_code == 401


def test_page_asks_only_for_the_code(web):
    c, _ = web
    r = c.get("/trade-view", headers=HTML)
    assert r.status_code == 401 and r.text.count("<input") == 1 and "Authenticator" in r.text
    assert KEY not in r.text and r.headers["cache-control"] == "no-store"


def test_health_open_and_webhook_keeps_its_own_secret(web):
    c, _ = web
    r = c.post("/webhook", json={"secret": "wrong", "symbol": "X", "action": "buy", "qty": 1, "price": 1})
    assert r.status_code in (401, 403) and "Login required" not in r.text  # refused by /webhook itself
    assert dl.OPEN_PATHS == {"/health", "/webhook"}


def test_right_code_opens_the_dashboard_and_the_session_ends_after_12h(web):
    c, clock = web
    r = login(c, code(clock["t"]))
    assert r.json() == {"ok": True}
    sc = r.headers["set-cookie"]
    assert all(x in sc for x in ("HttpOnly", "Secure", "SameSite=Lax", "Max-Age=43200"))
    assert c.get("/static/trade-view.html").status_code == 200
    dl.reset_state()  # a restart keeps the session
    assert c.get("/static/trade-view.html").status_code == 200
    clock["t"] += dl.SESSION_SEC + 1
    assert c.get("/static/trade-view.html", headers={"cookie": sc.split(";")[0]}).status_code == 401


def test_forged_or_old_key_cookie_is_refused(web):
    _, clock = web
    good = dl.make_cookie(KEY, clock["t"])
    assert dl.cookie_ok(KEY, good, clock["t"])
    exp, rest = good.split(".", 1)
    for v in ("", "x", "a.b.c", f"{int(exp) + 9}.{rest}", good[:-1], "9999999999.aa.\u00e9"):
        assert not dl.cookie_ok(KEY, v, clock["t"])
    assert not dl.cookie_ok("A" * 32, good, clock["t"])


def test_five_wrong_codes_lock_for_five_minutes(web):
    c, clock = web
    for left in (4, 3, 2, 1):
        r = login(c, bad(clock["t"]))
        assert r.status_code == 401 and r.json()["left"] == left
    r = login(c, bad(clock["t"]))
    assert r.status_code == 429 and r.json()["wait"] == 300
    clock["t"] += 299
    assert login(c, code(clock["t"])).status_code == 429  # even the right code waits
    assert "const w=1;" in c.get("/x", headers={**HTML, "cf-connecting-ip": "1.1.1.1"}).text
    assert login(c, code(clock["t"]), ip="2.2.2.2").status_code == 200  # someone else is not locked
    clock["t"] += 61
    assert login(c, code(clock["t"])).status_code == 200


def test_changing_address_does_not_beat_the_global_limit(web):
    c, clock = web
    for i in range(dl.GLOBAL_MAX):
        login(c, bad(clock["t"]), ip=f"9.9.9.{i}")
    assert login(c, code(clock["t"]), ip="8.8.8.8").status_code == 429
    clock["t"] += dl.LOCK_SEC
    assert login(c, code(clock["t"]), ip="8.8.8.8").status_code == 200


def test_a_code_works_once_and_expires(web):
    c, clock = web
    v = code(clock["t"])
    assert login(c, code(clock["t"], -90)).status_code == 401
    assert login(c, v).status_code == 200
    assert login(c, v).status_code == 401


@pytest.mark.parametrize("body", [b"", b"[]", b"{", b'{"code":null}', b"x" * 5000, '{"code":"\u0661\u0662\u0663\u0664\u0665\u0666"}'.encode()])
def test_bad_bodies_are_wrong_codes(web, body):
    c, _ = web
    assert c.post("/login", content=body).status_code == 401


def test_workflows_pass_with_the_token(web):
    c, _ = web
    p = "/static/trade-view.html"
    basic = base64.b64encode(f"bot:{TOKEN}".encode()).decode()
    assert c.get(p, headers={"authorization": f"Bearer {TOKEN}"}).status_code == 200
    assert c.get(p, headers={"authorization": f"Basic {basic}"}).status_code == 200
    assert c.get(p + f"?token={TOKEN}").status_code == 200
    for h in ("Bearer no", "Bearer ", "Basic !!", "Basic bm8=", TOKEN):
        assert c.get(p, headers={"authorization": h}).status_code == 401
    assert c.get(p + "?token=").status_code == 401


def test_unset_server_token_never_matches(web, monkeypatch):
    c, _ = web
    monkeypatch.setenv("KOTAK_NEO_API_TOKEN", "")
    assert c.get("/static/trade-view.html?token=", headers={"authorization": "Bearer "}).status_code == 401


def test_open_until_the_key_is_set_and_closed_on_a_bad_key(web, monkeypatch):
    c, clock = web
    monkeypatch.setenv("DASHBOARD_TOTP_SECRET", "not a key 0189")
    assert c.get("/static/trade-view.html").status_code == 401
    assert login(c, "123456").status_code == 503
    monkeypatch.setenv("DASHBOARD_TOTP_SECRET", "jbsw y3dp ehpk 3pxp jbsw y3dp ehpk 3pxp")  # spaces and case are fine
    assert login(c, code(clock["t"])).status_code == 200
    monkeypatch.setenv("DASHBOARD_TOTP_SECRET", "")
    c.cookies.clear()
    assert c.get("/static/trade-view.html").status_code == 200
    assert "getRandomValues" in c.get("/login-setup").text


def test_every_workflow_that_calls_the_bot_can_log_in():
    n = 0
    for f in glob.glob(".github/workflows/*.yml"):
        text = open(f).read()
        for job in yaml.safe_load(text)["jobs"].values():
            steps = job.get("steps") or []
            if "onrender.com" in str(steps):
                assert "~/.netrc" in steps[0].get("run", ""), f
                assert "secrets.KOTAK_NEO_API_TOKEN" in str(steps[0]["env"]), f
                n += 1
            for s in steps:
                if re.search(r"scripts/(view_speed|fo_candles_fetch)\.py", s.get("run", "")):
                    assert "KOTAK_NEO_API_TOKEN" in (s.get("env") or {}), f
    assert n >= 31


def test_first_time_setup_pops_up_until_later_or_a_key(web, monkeypatch):
    c, _ = web
    monkeypatch.setenv("DASHBOARD_TOTP_SECRET", "")
    p = "/static/trade-view.html"
    r = c.get(p, headers=HTML)
    assert r.status_code == 200 and "Set up dashboard login" in r.text and "DASHBOARD_TOTP_SECRET" in r.text
    assert "Set up dashboard login" not in c.get(p).text  # data calls and workflows are never answered with the page
    assert c.get("/static/qrcode.js").status_code == 200
    later = {**HTML, "cookie": f"{dl.LATER_COOKIE}=1"}
    assert "Set up dashboard login" not in c.get(p, headers=later).text
    monkeypatch.setenv("DASHBOARD_TOTP_SECRET", KEY)
    r = c.get(p, headers=later)  # "Later" never gets past the login
    assert r.status_code == 401 and "Set up dashboard login" not in r.text
    assert c.get("/login-setup", headers=later).status_code == 401
