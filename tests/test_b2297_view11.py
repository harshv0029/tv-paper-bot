"""B-2297 View 11 (user 2026-12-31): candles of a chosen symbol with the Buy / Sell signals of the 15-minute indicator; read only."""
import datetime as dt
import os
import re
import sys
from contextlib import closing

import numpy as np
import pandas as pd
import pytest

import indicator15 as I
import indicator15_chart as V
import main
from tests.test_b2281_indicator15 import SYMS, TODAY, candles, eng  # noqa: F401 - eng is a fixture

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
NOW = dt.datetime(2026, 12, 31, 15, 40)


def put(c, rows):
    c.executemany(f"INSERT INTO {I.MARKET_TABLE} (day, min, nifty, down, saved_ts) VALUES (?,?,?,?,1)", rows)
    c.commit()


def view(eng, symbol, frame, market=(), now=NOW):  # noqa: F811
    eng["frames"][symbol] = frame
    with closing(main.get_db()) as c:
        c.execute(f"DELETE FROM {I.MARKET_TABLE}")
        put(c, [(TODAY, mi, n, x) for mi, n, x in market])
        r = V.chart(main, c, symbol, now)
    day0 = pd.Timestamp(TODAY, tz="Asia/Kolkata").timestamp()
    r["signals"] = [a for a in r["signals"] if a["t"] >= day0]          # the days before have a stored market of their own
    return r


def test_sell_buy_and_unknown_market(eng):
    f = candles("weak", "15:15")
    r = view(eng, "S001.NS", f, [(660, -.01, .5), (675, -.01, .5), (690, .01, .5), (705, -.01, .2)])
    at = {(dt.datetime.fromtimestamp(a["t"], dt.timezone.utc) + dt.timedelta(minutes=330)).strftime("%H:%M"): a for a in r["signals"] if a["side"] != "BUY"}
    assert at["11:00"]["side"] == "SELL" and at["11:00"]["entry"] and at["11:00"]["stop"] > at["11:00"]["entry"] > at["11:00"]["target"]
    assert "11:30" not in at and "11:45" not in at                      # NIFTY up; too few stocks falling
    assert at["12:00"]["side"] == "SELL?" and "entry" not in at["12:00"]   # nothing saved for that candle: said, not guessed
    assert len(r["bars"]) == len(f) and r["market"]["min"] == 705 and not r["forming"]
    b = view(eng, "S002.NS", candles("dip", "13:15"), now=dt.datetime(2026, 12, 31, 13, 31))
    assert [(a["side"], a["result"]) for a in b["signals"]] == [("BUY", "waiting")]


def test_a_forming_candle_gives_no_signal(eng):
    mk = [(660, .01, .5), (675, -.01, .5)]
    assert view(eng, "S001.NS", candles("weak", "11:15"), mk, dt.datetime(2026, 12, 31, 11, 29))["signals"] == []
    assert len(view(eng, "S002.NS", candles("weak", "11:15"), [], dt.datetime(2026, 12, 31, 11, 30))["signals"]) == 2


def test_index_and_commodity_sell_once_a_day_and_never_buy(eng):
    mk = [(m, -.01, .5) for m in range(660, 766, 15)]
    r = view(eng, "^NSEI", candles("weak", "15:15"), mk)
    first, rest = r["signals"][0], r["signals"][1:]
    assert first["entry"] and first["target"] is None and first["stop"] == pytest.approx(first["entry"] * 1.0045, rel=1e-3) and all(a["repeat"] for a in rest) and rest
    g = view(eng, "GC=F", candles("weak", "15:15", open_min="09:00"))
    assert g["kind"] == "commodity" and g["signals"][0]["side"] == "SELL" and {a["side"] for a in g["signals"]} == {"SELL"}
    assert not [a for a in view(eng, "^NSEBANK", candles("dip", "13:15"))["signals"] if a["side"] == "BUY"]


def test_results_equal_the_backtest():
    import indicator15_replay as R
    rng = np.random.default_rng(5)
    f = candles("flat", "15:15")
    f["Close"] = 100 * np.exp(np.cumsum(rng.normal(0, .003, len(f))))
    f["Open"] = f["Close"].shift().fillna(100.0)
    f["High"], f["Low"] = f[["Open", "Close"]].max(axis=1) * 1.001, f[["Open", "Close"]].min(axis=1) * .999
    d, x = I._frame(f, 555, 930), I.series(f)
    for side, g, out in (("SELL", "short", 870), ("BUY", "long", 885)):
        t = [i for i in x.index[30::7] if i.hour * 60 + i.minute <= out - 15]
        a = [q["pct"] for q in V.trades("S001.NS", d, x, [(i, side) for i in t], pd.Timestamp("2027-01-05")) if "pct" in q]
        assert a == [round(q[1], 2) for q in R.walk(d, t, g, 2 * x["atr"].reindex(t), True, out)] and len(a) > 5


def test_the_newest_day_is_judged_on_the_five_sessions_the_bot_reads(eng):
    f = candles("weak", "11:15")
    f.loc[f["Date"].dt.normalize() == TODAY, "Volume"] = 600.0
    f.loc[f["Date"].dt.normalize() < f["Date"].dt.normalize().unique()[-5], "Volume"] = 1.0       # old quiet days would make today look loud
    assert not I.series(f).iloc[-1]["quiet"]
    assert [a["side"] for a in view(eng, "S001.NS", f, [(660, .01, .5), (675, -.01, .5)])["signals"]] == ["SELL"]


def test_the_market_check_is_saved_once_per_candle(eng):
    with closing(main.get_db()) as c:
        for h, mi in ((11, 14), (11, 16), (11, 17), (11, 26), (11, 31), (13, 0), (13, 16)):
            I.step(main, c, dt.datetime(2026, 12, 31, h, mi))
        rows = [dict(r) for r in c.execute(f"SELECT * FROM {I.MARKET_TABLE} ORDER BY min")]
    assert [r["min"] for r in rows] == [660, 675, 765] and rows[0]["nifty"] < 0 and rows[0]["down"] == pytest.approx(80 / 120, abs=1e-3)
    assert "indicator15_market" in main._GENERIC_MIRROR_UPSTASH_TABLES      # comes back after a wiped disk


def test_a_failing_record_does_not_stop_the_paper_rows(eng, monkeypatch):
    monkeypatch.setattr(I, "save_market", lambda *a: 1 / 0)
    eng["ltp"]["GC=F"], eng["frames"]["GC=F"] = 150000.0, candles("weak", open_min="09:00")
    with closing(main.get_db()) as c:
        I.step(main, c, dt.datetime(2026, 12, 31, 11, 32))
        assert c.execute(f"SELECT COUNT(*) FROM {I.TABLE}").fetchone()[0] == 1


def test_stored_days_and_page(eng, monkeypatch):
    from fastapi.testclient import TestClient
    with closing(main.get_db()) as c:
        assert V.market_rows(c)[("2026-12-30", 660)][0] < 0
    cl = TestClient(main.app)
    s = cl.get("/indicator15/symbols").json()
    assert [x["n"] for x in s["indexes"]] == ["NIFTY", "BANKNIFTY"] and len(s["shares"]) == len(SYMS) and len(s["commodities"]) == 4
    I.STATE["signals"] = {"S003.NS": {"side": "SELL", "ist": "11:16", "price": 1.0, "atr": 1.0}}
    r = cl.get("/indicator15/chart", params={"symbol": "S001.NS"}).json()
    assert r["bars"] and r["today"] == [{"s": "S003.NS", "n": "S003", "side": "SELL", "ist": "11:16"}]
    assert cl.get("/indicator15/chart", params={"symbol": "NOPE"}).status_code == 404
    monkeypatch.setattr(main, "fetch_ohlc", lambda *a: 1 / 0)
    assert cl.get("/indicator15/chart", params={"symbol": "S001.NS"}).status_code == 502
    html = cl.get("/trade-view11").text
    assert "READ ONLY" in html and "method:" not in html and "/indicator15/chart" in html
    tabs = open(os.path.join(ROOT, "static", "trade-view-tabs.html")).read()
    assert 'data-v="v11"' in tabs and 'data-src="/trade-view11"' in tabs


def test_the_chart_module_can_not_trade():
    src = open(os.path.join(ROOT, "indicator15_chart.py")).read()
    assert not re.search(r"kotak|place_|INSERT|UPDATE|DELETE|_paper_open|commit\(", src)
