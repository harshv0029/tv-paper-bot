"""B-2091: a real View 6 / news / MCX / index order is never sent while its paper row holds the SQLite write lock."""
import datetime as dt
import json
import sqlite3
import time

import pytest

import main


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "l.db"))
    main.init_db()
    monkeypatch.setattr(main, "_nse_regular_trading_day", lambda *a, **k: True)
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda *a, **k: 0)
    c = main.get_db()
    yield c
    c.close()


def _free() -> bool:
    c = sqlite3.connect(main.DB_PATH, timeout=0)
    try:
        c.execute("BEGIN IMMEDIATE")
        c.rollback()
        return True
    except sqlite3.OperationalError:
        return False
    finally:
        c.close()


def test_view6_real_entry_and_exit_run_with_the_lock_free(db, monkeypatch):
    v = next(x for x in main.FNO_MOMO_VARIANTS if x["gate"] == "basic")
    leg = {"contract": "NIFTY 24500 CE 31-Dec-2026", "lastPrice": 100.0, "pChange": 12.0, "optionType": "CE",
           "strikePrice": 24500, "underlyingValue": 24500, "expiryDate": "31-Dec-2026", "numberOfContractsTraded": 9999}
    snap = {"ok": True, "groups": {"NIFTY": [leg]}, "index_pct": {"NIFTY": 0.8, "INDIAVIX": 12.0}, "index_detail": {}}
    monkeypatch.setattr(main, "_fno_atm10_groups", lambda *a, **k: {"NIFTY": [leg]})
    monkeypatch.setattr(main, "_fno_ml_on_v6_entry", lambda *a, **k: [])
    monkeypatch.setitem(main._FNO_MOMO_STATES[v["tag"]], "last_scan_ts", 0.0)
    seen = []
    monkeypatch.setattr(main, "_fno_v6_real_entry", lambda *a, **k: seen.append(("entry", _free())) or "not_placed")
    monkeypatch.setattr(main, "_fno_v6_real_exit", lambda c, row, why: seen.append(("exit", _free(), row["contract"], why)))
    now = dt.datetime(2026, 12, 22, 11, 0)
    main._fno_momo_step(db, now=now, snapshot=snap, now_ts=1.8e9, variant=v)
    acts = main._fno_momo_step(db, now=now, snapshot=snap, now_ts=1.8e9 + 30, variant=v, quote=lambda *a: 50.0)
    assert acts[0]["reason"] == "trailing_sl"
    assert seen == [("entry", True), ("exit", True, leg["contract"], "View 6 paper exit trailing_sl @ 50.0")]
    r = db.execute("SELECT status, close_reason FROM fno_momo_paper_trades").fetchall()
    assert [tuple(x) for x in r] == [("closed", "trailing_sl")]


@pytest.mark.parametrize("kind", ["mcx", "idx"])
def test_intraday_twin_real_close_runs_with_the_lock_free(db, monkeypatch, kind):
    import pandas as pd
    seen = []
    df = pd.DataFrame({x: [1.0] for x in ("Open", "High", "Low", "Close")}, index=[pd.Timestamp("2026-12-22 10:00")])
    row = {"state_json": json.dumps({"stop": 0.9, "e": 1.0}), "last_bar_ts": "2026-12-22 09:00", "id": 1}
    cell = {"dir": "long", "tag": "t", "symbol": "X"}
    monkeypatch.setattr(getattr(main, f"_{kind}_ip"), "step_bar", lambda *a, **k: (1.1, "stop"))
    monkeypatch.setattr(main, f"_{kind}_ip_real_close", lambda *a, **k: seen.append(_free()))
    args = (db, cell, row, df, None, time.time()) + ((930,) if kind == "idx" else ())
    assert getattr(main, f"_{kind}_ip_advance")(*args) is True
    assert seen == [True]


def test_news_real_open_and_close_run_with_the_lock_free(db, monkeypatch):
    seen = []
    hot = {"actionable": True, "confident": True, "publishers": ["a", "b"], "event": "e", "headline": "h"}
    cold = {"actionable": False, "confident": False, "publishers": [], "event": None, "headline": None}
    want = {"short": hot, "long": cold}  # good news: the short side is contradicted, a long opens
    monkeypatch.setattr(main.news_signals, "confirmation", lambda stock, d: want[d])
    monkeypatch.setattr(main, "_news_late_entry_ok", lambda *a, **k: True)
    monkeypatch.setattr(main, "_news_real_open", lambda *a, **k: seen.append(("open", _free())) or False)
    monkeypatch.setattr(main, "_news_real_close", lambda *a, **k: seen.append(("close", _free())) or False)
    now = time.time()
    main._news_trades_step(db, "AAA.NS", {"score": 0.5}, now, 100.0)
    want.update(short=cold)
    main._news_trades_step(db, "AAA.NS", {"score": 0.5}, now + 60, 90.0)
    assert seen == [("open", True), ("close", True)]
