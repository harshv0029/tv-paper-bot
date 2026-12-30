"""B-2089: the daily trend of every executed trade is stored, record only."""
import inspect
import re
import time
from contextlib import closing

import numpy as np
import pandas as pd
import pytest

import main
import trend_flags as tf

IM = main._trend_flags_index_map()


def frame(slope, n=200, end="2026-12-21", noise=0.0):
    d = pd.bdate_range(end=end, periods=n)
    c = 1000 + slope * np.arange(n) + noise * np.sin(np.arange(n) * 1.3)
    return pd.DataFrame({"Date": d, "Open": c, "High": c + 3, "Low": c - 3, "Close": c})


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    main._TREND_FLAGS_STATUS.update(day=None, failed=set())
    with closing(main.get_db()) as c:
        yield c


def test_states_and_no_lookahead():
    assert tf.flag_for_day(frame(4), "2026-12-22")["state"] == "up"
    assert tf.flag_for_day(frame(-3), "2026-12-22")["state"] == "down"
    assert tf.flag_for_day(frame(0, noise=8), "2026-12-22")["state"] == "sideways"
    assert tf.flag_for_day(frame(4, n=40), "2026-12-22") == {"state": "unknown", "bars": 40}
    assert tf.flag_for_day(None, "2026-12-22") is None
    df = frame(4)
    a = tf.flag_for_day(df, "2026-12-01")
    df.loc[df.Date >= "2026-12-01", ["High", "Low", "Close"]] = 1.0  # the trade day and later never count
    assert tf.flag_for_day(df, "2026-12-01") == a


@pytest.mark.parametrize("raw,want", [
    ("LAURUSLABS.NS", ("LAURUSLABS.NS", None)), ("NIFTY:PUT", ("^NSEI", "PE")), ("GOLDM:CALL", ("GC=F", "CE")),
    ("V6:MIDCPNIFTY 14550 CE 29-Dec-2026", ("NIFTY_MID_SELECT.NS", "CE")), ("RELIANCE:PUT", ("RELIANCE.NS", "PE")),
    ("^NSEBANK", ("^NSEBANK", None)), ("CEATLTD.NS", ("CEATLTD.NS", None)), ("PETRONET.NS", ("PETRONET.NS", None)),
    ("__reconciled__", (None, None)), ("", (None, None))])
def test_underlying(raw, want):
    assert tf.underlying_of(raw, IM) == want


def test_every_source_reads_and_only_executed_entries_count(conn):
    now = time.time()
    day = main.ist_now().strftime("%Y-%m-%d")
    ins = lambda sym, side, st, tag, det=None: conn.execute(
        "INSERT INTO real_trades (ts, day, symbol, side, status, strategy, detail) VALUES (?,?,?,?,?,?,?)",
        (now, day, sym, side, st, tag, det))
    ins("AAA.NS", "S", "confirmed", "orb-range-short")
    ins("BBB.NS", "B", "confirmed", "x")
    ins("CCC.NS", "B", "skipped_strategy_not_viable", "x")
    ins("DDD.NS", "S", "confirmed", "x", "[exit] stop")
    conn.execute("INSERT INTO real_fo_trades (ts, day, leg_key, side, status, detail) VALUES (?,?,?,?,?,?)",
                 (now, day, "NIFTY:PUT", "B", "confirmed", "reason: entry strategy_tag=idx_x; ok"))
    conn.commit()
    trades, errors = tf.executed_trades(conn, IM, now - 60)
    assert errors == {}  # every table and column in SOURCES exists
    assert {(t["symbol"], t["direction"], t["strategy"]) for t in trades} == {
        ("AAA.NS", "short", "orb-range-short"), ("BBB.NS", "long", "x"), ("^NSEI", "short", "idx_x")}


def test_pass_stores_once_and_endpoint_joins(conn, monkeypatch):
    now = time.time()
    day = main.ist_now().strftime("%Y-%m-%d")
    for s in ("AAA.NS", "BAD.NS"):
        conn.execute("INSERT INTO real_trades (ts, day, symbol, side, status, strategy, order_id) VALUES (?,?,?,'S','confirmed','t','ORDER-ID-X')",
                     (now, day, s))
    conn.commit()
    calls = []

    def fetch(sym, period, interval):
        calls.append((sym, interval))
        if sym == "BAD.NS":
            raise RuntimeError("no data")
        return frame(4, end=(pd.Timestamp(day) - pd.offsets.BDay(1)).strftime("%Y-%m-%d"))
    monkeypatch.setattr(main, "fetch_ohlc", fetch)
    assert main._trend_flags_pass()["stored"] == 1
    main._trend_flags_pass()
    assert sorted(calls) == [("AAA.NS", "1d"), ("BAD.NS", "1d")]  # stored rows and failed symbols are not fetched again
    out = main.get_trade_trend_flags(days=2)
    by = {t["symbol"]: t for t in out["trades"]}
    assert by["AAA.NS"]["trend"] == "up" and by["AAA.NS"]["relation"] == "against"
    assert by["BAD.NS"]["relation"] == "pending" and "ORDER-ID-X" not in str(out)
    assert "trades" not in main.get_trade_trend_flags(days=2, summary_only=1)


def test_loop_stays_out_of_market_hours_and_waits_for_the_restore(monkeypatch):
    ran = []
    monkeypatch.setattr(main, "_trend_flags_pass", lambda: ran.append(1) or {})
    monkeypatch.setattr(main, "_git_tier_hydrated", {"trend_day_flags"})
    at = lambda h, m: monkeypatch.setattr(main, "ist_now", lambda: main.dt.datetime(2026, 12, 22, h, m))
    for h, m, want in ((9, 0, 0), (12, 0, 0), (15, 44, 0), (15, 45, 1), (20, 0, 2)):
        at(h, m)
        main._trend_flags_loop(sleep=lambda s: None, rounds=1)
        assert len(ran) == want, (h, m)
    monkeypatch.setattr(main, "_git_tier_hydrated", set())
    main._trend_flags_loop(sleep=lambda s: None, rounds=1)
    assert len(ran) == 2


def test_git_tier_no_upstash_and_restored_after_a_wipe(conn, monkeypatch):
    assert "trend_day_flags" in main._GENERIC_MIRROR_GIT_TIER and "trend_day_flags" not in main._GENERIC_MIRROR_UPSTASH_TABLES
    assert "trend_day_flags" in open(".github/workflows/table-git-sync.yml").read()

    class R:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"rows": [{"day": "2026-12-22", "symbol": "LAURUSLABS.NS", "state": "up", "adx": 28.9}]}
    monkeypatch.setattr(main.requests, "get", lambda *a, **k: R())
    monkeypatch.setattr(main, "_GENERIC_MIRROR_GIT_TIER", ("trend_day_flags",))
    monkeypatch.setattr(main, "_git_tier_hydrated", set())
    main.hydrate_git_tier_tables()
    assert conn.execute("SELECT state FROM trend_day_flags").fetchone()[0] == "up"


def test_nothing_on_an_order_path_reads_it():
    users = {n for n, f in vars(main).items() if inspect.isfunction(f) and f.__module__ == "main"
             and re.search(r"trend_flags|trend_day_flags", inspect.getsource(f))}
    assert not {u for u in users if re.search(r"entry|exit|_sl_|stop_loss|qty|auto_signal", u)}, users
