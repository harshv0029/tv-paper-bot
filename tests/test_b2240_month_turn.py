"""B-2240 (B-2022 daily discovery, 28-Dec-2026): the turn of the month, two View 8 paper variants."""
import json

import numpy as np
import pandas as pd

import oi_washout as W
import strategy_registry as sr
from tests.test_b2123_oi_washout import SIG, env, reasons, step  # noqa: F401

ROWS = {f"S{i}": {"sym": f"S{i}", "close": 100.0, "atr": 2.0, "night63": float(i)} for i in range(70)}


def lists(day, rows=ROWS):
    return W.month_lists(rows, pd.Timestamp(day))


def test_lists_only_near_their_day_highest_first():
    p = lists("2026-12-31")
    assert [r["sym"] for r in p["month_long"]] == [f"S{i}" for i in range(69, 49, -1)] and p["month_short"] == []
    got = {k: [f"{d:%d}" for d in pd.bdate_range("2026-12-01", "2026-12-31") if lists(d)[k]] for k in ("month_long", "month_short")}
    assert got == {"month_long": ["28", "29", "30", "31"], "month_short": ["11", "14", "15", "16", "17"]}


def test_no_list_when_few_stocks_can_be_ranked():
    assert lists("2026-12-31", dict(list(ROWS.items())[:59])) == {"month_long": [], "month_short": []}


def test_night63_is_overnight_less_daytime_gain_and_needs_every_day():
    days = pd.bdate_range("2026-09-01", periods=70)
    c = 100 * 1.01 ** np.arange(70)
    cash = pd.DataFrame({"sym": "A", "ts": days, "o": c * 1.005, "h": c * 1.01, "l": c * .99, "c": c, "adj": c * .5})
    oi = pd.DataFrame({"sym": "A", "date": days, "oi": 100.0})
    want = 63 * ((1.01 * 1.005 - 1) - (1 / 1.005 - 1)) * 100
    assert abs(W.compute(cash, oi, days[-1])["rows"]["A"]["night63"] - want) < 1e-3
    assert "night63" not in W.compute(cash.iloc[8:], oi, days[-1])["rows"]["A"]
    cash.loc[30, "o"] = 200.0  # a bad print: not ranked
    assert "night63" not in W.compute(cash, oi, days[-1])["rows"]["A"]


def test_trading_days_left(env):
    assert W.month_days_left(env["m"] if "m" in env else __import__("main"), "2026-12-30") == 1
    assert W.month_days_left(__import__("main"), "2026-12-31") == 0
    assert W.month_days_left(__import__("main"), "2026-12-16") == 10  # 25-Dec is a holiday


def test_long_not_opened_before_the_last_day(env):
    env["list"] = {"signal_date": "2026-12-28", "signals": [], "month_long": [dict(SIG, why="x")]}
    assert step(29) is None and reasons() == ["skipped_not_the_entry_day"]


def test_short_opens_with_ten_days_left_and_ends_on_day_five(env):
    env["list"] = {"signal_date": "2026-12-16", "signals": [], "month_short": [dict(SIG, why="x")]}
    r = step(17)
    assert r["tag"] == W.TAG_MON_S and r["direction"] == "short" and json.loads(r["state"])["risk"] == 20.0
    env["px"]["F1"] = 395.0
    assert step(22, 15, 21)["status"] == "open"
    r = step(23, 15, 21)
    assert r["status"] == "closed" and r["close_reason"] == "time_5d" and r["net_inr"] > 0


def test_registered_paper_only():
    rows = [s for s in sr.REGISTRY if "B-2240" in s.source]
    assert len(rows) == len(json.load(open("docs/backtest_data/b2240_month_turn_20261228.json"))["rows"]) and all(s.entry_fn is None for s in rows)
    for t in (W.TAG_MON_L, W.TAG_MON_S):
        s = next(x for x in rows if x.name == t)
        assert "ACTIVE paper plan in View 8" in s.notes and s.metrics.pfnet > 1
