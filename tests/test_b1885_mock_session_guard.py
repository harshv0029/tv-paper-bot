"""B-1885: off-day live ticks (a Saturday mock / DR drill) never open real trading unless the date is a listed or
confirmed special session; the mock session is logged once as `mock_session_detected`."""
import datetime as dt
import sqlite3

import main

SAT_1000 = dt.datetime(2026, 12, 5, 10, 0)
MON_1000 = dt.datetime(2026, 12, 7, 10, 0)


def _ticks(monkeypatch, open_=True):
    ev = {"open": open_, "reason": "3 symbols printed within 120s", "symbols": ["RELIANCE.NS"], "count": 3}
    monkeypatch.setattr(main, "_market_live_evidence", lambda seg="nse": dict(ev, segment=seg))
    monkeypatch.setattr(main, "_market_live_open", lambda seg="nse": open_)


def test_saturday_ticks_are_mock_and_never_open(monkeypatch):
    monkeypatch.setattr(main, "ist_now", lambda: SAT_1000)
    monkeypatch.delenv("CONFIRMED_SPECIAL_SESSIONS", raising=False)
    _ticks(monkeypatch)
    main._MOCK_SESSION_SEEN.clear()
    assert main._tick_open_override(None, "nse") is False
    assert main._tick_open_override(None, "mcx") is False
    ev = main._mock_session_check("nse")
    assert ev and ev["ticks_open"] and ev["listed_mock"]
    assert ("nse", "2026-12-05") in main._MOCK_SESSION_SEEN


def test_unlisted_sunday_ticks_are_mock(monkeypatch):
    sun = dt.datetime(2026, 12, 13, 11, 0)
    monkeypatch.setattr(main, "ist_now", lambda: sun)
    monkeypatch.delenv("CONFIRMED_SPECIAL_SESSIONS", raising=False)
    _ticks(monkeypatch)
    assert main._tick_open_override(None, "nse") is False
    assert "no exchange circular" in main._mock_session_check("nse")["why"]


def test_confirmed_or_listed_special_session_still_opens(monkeypatch):
    sun = dt.datetime(2026, 12, 13, 11, 0)
    monkeypatch.setattr(main, "ist_now", lambda: sun)
    _ticks(monkeypatch)
    monkeypatch.setenv("CONFIRMED_SPECIAL_SESSIONS", "2026-12-13")
    assert main._mock_session_check("nse") is None
    assert main._tick_open_override(None, "nse") is True
    monkeypatch.delenv("CONFIRMED_SPECIAL_SESSIONS")
    monkeypatch.setitem(main.NSE_SPECIAL_SESSIONS, "2026-12-13", (600, 900))
    assert main._tick_open_override(None, "nse") is True


def test_regular_weekday_is_never_mock(monkeypatch):
    monkeypatch.setattr(main, "ist_now", lambda: MON_1000)
    _ticks(monkeypatch)
    assert main._mock_session_check("nse") is None
    assert main._mock_session_check("mcx") is None


def test_mock_session_logged_once_and_no_open_event(monkeypatch):
    monkeypatch.setattr(main, "ist_now", lambda: SAT_1000)
    monkeypatch.delenv("CONFIRMED_SPECIAL_SESSIONS", raising=False)
    _ticks(monkeypatch)
    main._MOCK_SESSION_SEEN.clear()
    main._MARKET_OPEN_STATE.clear()
    logged = []
    monkeypatch.setattr(main, "_log_real_order_event", lambda conn, sym, leg, event, **k: logged.append((sym, event)))
    monkeypatch.setattr(main, "_segment_open_now", lambda seg: False)
    monkeypatch.setattr(main, "_expire_open_triggers", lambda conn: None)
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE real_order_events (symbol TEXT, event TEXT, ts REAL)")
    fired = main._market_open_event_check(conn, protect=lambda: {}, replay=lambda c, force=False: {})
    assert fired == []
    assert ("MARKET:NSE", "mock_session_detected") in logged
    n = len(logged)
    main._market_open_event_check(conn, protect=lambda: {}, replay=lambda c, force=False: {})
    assert len(logged) == n  # once per segment per day
