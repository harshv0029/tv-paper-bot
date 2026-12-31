"""B-2265 (B-2022 daily discovery, 30-Dec-2026): days on which most F&O stocks moved the same way, two View 8 paper variants."""
import json

import pandas as pd
import pytest

import oi_washout as W
import strategy_registry as sr
from tests.test_b2123_oi_washout import SIG, env, step  # noqa: F401

DAYS = pd.bdate_range("2025-11-03", periods=260)
SYMS = [f"S{i:02d}" for i in range(80)]
ROWS = {s: {"sym": s, "close": 100.0, "atr": 2.0, "night63": float(i)} for i, s in enumerate(SYMS)}


def run(shares, rows=ROWS, bars=260):
    """shares: {sessions before the last: how many of the 80 stocks fall (others rise)}; other days half fall and half rise."""
    price, out = dict.fromkeys(SYMS, 100.0), []
    for i, d in enumerate(DAYS):
        fall = shares.get(len(DAYS) - 1 - i, 40)
        for j, s in enumerate(SYMS):
            price[s] *= .995 if ((j + i) % 80) < fall else 1.005
            out.append((s, d, price[s]))
    x = pd.DataFrame(out, columns=["sym", "ts", "c"])
    x = x.assign(o=x.c, h=x.c, l=x.c, adj=x.c * .5)
    x.loc[(x.sym == "S07") & (x.ts == DAYS[-60]), "h"] = 1000.0  # far from its high
    oi = x[["sym", "ts"]].rename(columns={"ts": "date"}).assign(oi=100.0)
    return W.breadth_lists(rows, x[x.ts >= DAYS[-bars]], oi[oi.date >= DAYS[-90]], DAYS[-1])


def test_two_broad_falls_give_the_lowest_night63_first():
    r = run({0: 56, 1: 56})
    assert [x["sym"] for x in r["wash_long"]] == SYMS[:20] and r["thrust_long"] == [] and r["breadth"] == {"down_pct": 70.0, "up_pct": 30.0, "stocks": 80}
    assert "70% and 70%" in r["wash_long"][0]["why"]


@pytest.mark.parametrize("shares", [{0: 56}, {0: 55, 1: 56}, {0: 56, 1: 56, 2: 56}, {0: 56, 1: 56, 5: 60, 6: 60}])
def test_no_washout_list(shares):
    """One day only, just under the limit, already true the day before, already true on one of the 5 sessions before."""
    assert run(shares)["wash_long"] == []


def test_washout_again_after_five_quiet_sessions():
    assert len(run({0: 56, 1: 56, 6: 60, 7: 60})["wash_long"]) == 20


def test_broad_rise_gives_the_stocks_nearest_their_high():
    r = run({0: 8})
    got = [x["sym"] for x in r["thrust_long"]]
    assert len(got) == 20 and "S07" not in got and r["wash_long"] == []
    assert run({0: 9})["thrust_long"] == [] and run({0: 8, 3: 8})["thrust_long"] == []
    assert run({0: 8}, bars=150)["thrust_long"] == []  # no 250-day high without 200 days of prices


def test_no_list_when_few_stocks_can_be_ranked():
    assert run({0: 56, 1: 56}, dict(list(ROWS.items())[:59]))["wash_long"] == []


@pytest.mark.parametrize("key,tag,hold", [("wash_long", W.TAG_WASH, 3), ("thrust_long", W.TAG_THRUST, 10)])
def test_opens_on_paper_and_has_its_own_hold(env, key, tag, hold):
    env["list"] = {"signal_date": "2026-12-16", "signals": [], key: [dict(SIG, why="x")]}
    r = step(17)
    assert r["tag"] == tag and r["direction"] == "long" and json.loads(r["state"])["risk"] == 40.0 * W.RULES[tag]["atr_k"] / 8
    assert W.RULES[tag]["hold"] == hold and W.RULES[tag]["be"] is None
    if hold == 3:
        assert step(18, 15, 21)["status"] == "open"
        r = step(21, 15, 21)
        assert r["status"] == "closed" and r["close_reason"] == "time_3d"


def test_registered_paper_only():
    rows = [s for s in sr.REGISTRY if "B-2265" in s.source]
    assert len(rows) == len(json.load(open("docs/backtest_data/b2265_breadth_20261230.json"))["rows"]) and all(s.entry_fn is None for s in rows)
    for t in (W.TAG_WASH, W.TAG_THRUST):
        s = next(x for x in rows if x.name == t)
        assert "ACTIVE paper plan in View 8" in s.notes and s.metrics.pfnet > 1
