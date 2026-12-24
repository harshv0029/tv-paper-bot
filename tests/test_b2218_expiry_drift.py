"""B-2218 (B-2022 daily discovery, 24-Dec-2026): drift around the monthly expiry, two View 8 paper variants."""
import json

import pandas as pd

import oi_washout as W
import strategy_registry as sr
from tests.test_b2123_oi_washout import SIG, env, reasons, step  # noqa: F401

ROWS = {s: {"sym": s, "close": 100.0, "atr": 2.0, "oi_chg_pct": 0.0, "move_atr": 0.0, "move20_atr": v}
        for s, v in {"A": -0.4, "B": -1.0, "C": -2.0, "D": 1.0}.items()}


def lists(day, front="2026-12-29", rows=ROWS):
    return W.expiry_lists(rows, pd.Timestamp(day), pd.Timestamp(front))


def test_long_list_only_on_expiry_day_weakest_first():
    p = lists("2026-12-29")
    assert [r["sym"] for r in p["expiry_long"]] == ["C", "B"] and p["expiry_short"] == []
    assert lists("2026-12-28") == {"expiry_long": [], "expiry_short": []}


def test_short_list_five_to_seven_weekdays_before():
    got = [d for d in pd.bdate_range("2026-12-14", "2026-12-29") if lists(d)["expiry_short"]]
    assert [f"{d:%d}" for d in got] == ["18", "21", "22"]


def test_at_most_twenty_and_a_stock_without_twenty_days_is_left_out():
    many = {f"S{i}": dict(ROWS["B"], sym=f"S{i}", move20_atr=-1 - i / 100) for i in range(30)}
    many["N"] = {"sym": "N", "close": 1.0, "atr": 1.0}
    p = lists("2026-12-29", rows=many)["expiry_long"]
    assert len(p) == W.WEAK_TOP and p[0]["sym"] == "S29"


def _short(day):
    return dict(SIG, move20_atr=-1.2, front_exp="2026-12-29", why="weak")


def test_short_opens_only_with_exactly_five_trading_days_left(env):  # 25-Dec is a holiday: 21-Dec is the day, not 22-Dec
    env["list"] = {"signal_date": "2026-12-22", "signals": [], "expiry_short": [_short(22)]}
    assert step(23) is None and reasons() == ["skipped_not_the_entry_day"]


def test_short_profits_from_a_fall_and_ends_on_expiry_day(env):
    env["list"] = {"signal_date": "2026-12-21", "signals": [], "expiry_short": [_short(21)]}
    r = step(22)
    assert r["tag"] == W.TAG_EXP_S and r["direction"] == "short" and json.loads(r["state"])["risk"] == 20.0
    env["px"]["F1"] = 395.0
    assert step(28, 15, 21)["status"] == "open"
    r = step(29, 15, 21)
    assert r["status"] == "closed" and r["close_reason"] == "time_5d" and r["net_inr"] > 0


def test_short_stop_is_above_the_entry(env):
    env["list"] = {"signal_date": "2026-12-21", "signals": [], "expiry_short": [_short(21)]}
    step(22)
    env["px"]["F1"] = 419.0
    assert step(23)["status"] == "open"
    env["px"]["F1"] = 420.0
    assert step(23, 11)["close_reason"] == "stop_4atr"


def test_long_opens_the_day_after_expiry_in_the_next_contract(env):
    env["fut"].update(expiry="2027-01-26", kotak_trading_symbol="BEL27JANFUT")
    env["list"] = {"signal_date": "2026-12-29", "signals": [], "expiry_long": [dict(SIG, front_exp="2026-12-29", why="weak")]}
    r = step(30)
    assert r["tag"] == W.TAG_EXP_L and r["direction"] == "long" and r["fut_symbol"] == "BEL27JANFUT"
    env["px"]["F1"] = 380.0
    assert step(31)["close_reason"] == "stop_4atr"


def test_registered_paper_only_with_every_tested_rule():
    rows = [s for s in sr.REGISTRY if "B-2218" in s.source]
    assert len(rows) == 70 and all(s.entry_fn is None for s in rows)
    for t in (W.TAG_EXP_L, W.TAG_EXP_S):
        s = next(x for x in rows if x.name == t)
        assert "ACTIVE paper plan in View 8" in s.notes and s.metrics.pfnet > 1
