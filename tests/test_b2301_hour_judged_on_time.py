"""B-2301 / B-2302 (user 2026-12-31: "Why no check done at proper time of 12:15"): the stock list is ready before the hour, a missing daily candle is built
from its 5-minute candles, and an hour that was not judged says why."""
import datetime as dt
from contextlib import closing

import numpy as np
import pandas as pd
import pytest

import breadth_shares as B
import main
import market_day as M
from tests.test_b2267_market_day import SYMS, TODAY, eng, moves  # noqa: F401 - eng is a fixture

PREV, BEFORE = "2026-12-29", "2026-12-28"


def daily(last, as_text=False):
    d = pd.bdate_range(end=last, periods=300)
    d = [f"{x:%Y-%m-%d}" for x in d] if as_text else d.tz_localize("Asia/Kolkata")
    return pd.DataFrame({"Date": d, "Open": 100.0, "High": 101.0, "Low": 99.0, "Close": 100.0, "Volume": 1e6})


def five(day=PREV, n=75, px=102.0):
    t = pd.date_range(f"{day} 09:15", periods=n, freq="5min", tz="Asia/Kolkata").tz_convert("UTC")
    c = np.linspace(px, px + 1, n)
    return pd.DataFrame({"Date": t, "Open": c, "High": c + .5, "Low": c - .5, "Close": c, "Volume": 10.0})


@pytest.mark.parametrize("as_text", [False, True])
def test_the_missing_candle_is_built_from_the_whole_session(as_text):
    d = B.with_session(daily(BEFORE, as_text), pd.concat([five(BEFORE), five()], ignore_index=True), PREV, BEFORE)
    r = d.iloc[-1]
    assert len(d) == 301 and str(r["Date"])[:10] == PREV and (r["Open"], r["High"], r["Low"], r["Close"], r["Volume"]) == (102.0, 103.5, 101.5, 103.0, 750.0)
    assert (type(d["Date"].iloc[-1]), len(B.panel({"A": d})["c"])) == (type(d["Date"].iloc[0]), 301)


@pytest.mark.parametrize("df,df5", [
    (daily(PREV), five()), (daily("2026-12-24"), five()), (daily(BEFORE), five(n=60)), (daily(BEFORE), five(BEFORE)), (daily(BEFORE), None),
    (daily(BEFORE), five(px=50.0)), (daily(BEFORE), five().iloc[3:]), (None, five())])
def test_no_candle_is_made_up(df, df5):
    assert B.with_session(df, df5, PREV, BEFORE) is df          # there already, two missing, half a day, wrong day, a split, no open


def test_the_loader_asks_for_5_minute_candles_only_when_the_day_is_missing(monkeypatch):
    asked = []
    frames = {"A.NS": daily(PREV), "B.NS": daily(BEFORE), "C.NS": daily(BEFORE)}

    def fetch(s, p, tf):
        asked.append((s, tf))
        if tf == "5m" and s == "C.NS":
            raise ValueError("none")
        return frames[s] if tf == "1d" else five()
    monkeypatch.setattr(main, "fetch_ohlc", fetch)
    last = [str(main._breadth_load(s, TODAY)["Date"].iloc[-1])[:10] for s in frames]
    assert last == [PREV, PREV, BEFORE] and [a for a in asked if a[1] == "5m"] == [("B.NS", "5m"), ("C.NS", "5m")]


def test_a_second_try_reads_only_what_was_missing():
    calls, late = [], {"on": False}

    def load(s):
        calls.append(s)
        return daily(PREV) if late["on"] or int(s[1:4]) >= 40 else daily(BEFORE)
    B.STATE["day"] = None
    try:
        assert not B.ensure(TODAY, PREV, SYMS, load, thread=False) and "80 of 120" in B.STATE["note"]
        calls.clear()
        late["on"], B.STATE["next"] = True, 0
        assert B.ensure(TODAY, PREV, SYMS, load, thread=False) and len(calls) == 40 and not B.STATE["frames"]
    finally:
        B.STATE["day"] = None


def at(eng, mins):
    eng["min"] = mins
    with closing(main.get_db()) as c:
        return M.enter(main, c)


def test_a_restart_before_the_hour_builds_the_list_first(eng, monkeypatch):
    base = B.STATE["lists"]
    B.STATE.update(ready=False, lists={})
    asked = []
    monkeypatch.setattr(B, "ensure", lambda *a, **k: asked.append(eng["min"]) or B.STATE["ready"])
    at(eng, 12 * 60)                                            # 12:00, three minutes after the restart
    assert asked and M.STATE["daily"]
    B.STATE.update(ready=True, lists=base)
    eng["ltp"], eng["idx"] = moves(108), 98.5
    assert at(eng, 12 * 60 + 16) == 1                           # 12:15 is judged and NIFTY's short opens
    j = M.status()
    assert "nifty_down1" in j["judged"]["12:15"] and j["judged"]["10:15"].startswith("not judged since the last restart") and j["stock_list"]["stocks"] == 120


def test_an_hour_without_the_list_says_why(eng):
    B.STATE.update(ready=False, busy=True, lists={}, note="190 of 250 stocks have the candle of 2026-12-29")
    at(eng, 12 * 60 + 5)
    at(eng, 12 * 60 + 20)
    assert "12:15" not in M.status()["judged"]
    at(eng, 12 * 60 + 31)
    assert M.status()["judged"]["12:15"] == "not judged: stock list not ready (190 of 250 stocks have the candle of 2026-12-29)"
    assert [r for r in eng["remarks"] if r[2] == "skipped_hour_not_judged"] and not M.status()["stock_list"]["ready"]
    n = len(eng["remarks"])
    at(eng, 12 * 60 + 32)
    assert not [r for r in eng["remarks"][n:] if r[2] == "skipped_hour_not_judged"]       # said once


def test_nothing_is_asked_for_outside_the_day(eng, monkeypatch):
    monkeypatch.setattr(B, "ensure", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(M, "daily", lambda *a: 1 / 0)
    for mins in (9 * 60, 13 * 60 + 40, 15 * 60 + 20):
        M.prepare(main, TODAY, mins)


def test_the_broad_rise_swing_uses_the_days_list_when_its_own_candles_are_missing(eng, monkeypatch):
    seen = []
    monkeypatch.setattr(main, "_list_swing_enter", lambda c, tag, rows, *a, **k: seen.append((tag, [r[0] for r in rows])) or len(rows))
    monkeypatch.setattr(main, "ist_midnight_epoch", lambda n: 0.0)
    B.STATE["lists"].update(rise=[{"symbol": "S001.NS", "atr": 2.0, "score": .99}], up_pct=92.0, stocks=120)
    old = {s: daily(BEFORE) for s in SYMS}
    with closing(main.get_db()) as c:
        assert main._run_breadth_rise_entries(c, old, 90_000.0, TODAY) >= 1 and seen[0] == (B.TAG_RISE, ["S001.NS"])
        B.STATE["ready"] = False
        assert main._run_breadth_rise_entries(c, old, 90_000.0, TODAY) == 0
    assert dt.date.fromisoformat(TODAY)
