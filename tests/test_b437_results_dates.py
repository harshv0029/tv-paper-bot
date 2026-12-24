"""B-437: dates of quarterly results from NSE's announcement list, and the results-gap replay that waits for them. No network."""
import datetime as dt
import json
import os
import sys

import numpy as np
import pandas as pd
import pytest
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "docs", "research")]
import results_gap_b437 as G  # noqa: E402
from scripts import officer_exits_collect as C  # noqa: E402


@pytest.mark.parametrize("text,want", [
    ("Financial Result Updates ABC Limited has submitted to the Exchange, the financial results for the period ended September 30, 2026.", True),
    ("Outcome of Board Meeting The Board approved the Un-Audited Financial Results for the quarter", True),
    ("Board Meeting Intimation to consider and approve the financial results for the quarter", False),
    ("Copy of Newspaper Publication of financial results", False), ("Trading Window closure pending financial results", False),
    ("Dividend declared", False)])
def test_only_announcements_that_give_out_results(text, want):
    assert bool(C.results(text)) is want


def test_collect_results_uses_the_same_pages_and_keeps_no_text():
    day = dt.date(2026, 11, 3)
    body = json.dumps([{"symbol": "ABC", "desc": "Financial Result Updates", "an_dt": "03-Nov-2026 16:20:00", "attchmntText": "financial results for the quarter"},
                       {"symbol": "XYZ", "desc": "Change", "an_dt": "03-Nov-2026 16:20:00", "attchmntText": "Mr A has resigned as Chief Financial Officer"}]).encode()
    get = lambda u: (200, body)  # noqa: E731
    p = C.collect({}, day, day, get, 0, pick=C.results)
    assert [(r["symbol"], r["ist"], r["role"], r["text"]) for r in p["items"]] == [("ABC", "2026-11-03 16:20:00", "results", "")]
    assert [r["symbol"] for r in C.collect({}, day, day, get, 0)["items"]] == ["XYZ"]


def test_the_evening_job_runs_both():
    steps = yaml.safe_load(open(os.path.join(ROOT, ".github/workflows/market-history.yml")))["jobs"]["officer_exits"]["steps"]
    runs = [s.get("run", "") for s in steps]
    assert any(r.endswith("officer_exits_collect.py --publish") for r in runs) and any("--what results --publish" in r for r in runs)


def _bars(gap_pct, close_pct, low_pct=0.0):
    n, d = 130, pd.bdate_range("2026-01-01", periods=130)
    c = 100 + 0.2 * np.sin(np.arange(n))
    o = np.r_[c[0], c[:-1] * (1 + 0.002 * np.cos(np.arange(n - 1)))]
    df = pd.DataFrame({"Open": o, "High": np.maximum(o, c) + 1, "Low": np.minimum(o, c) - 1, "Close": c}, index=d)
    i = 120
    op = c[i - 1] * (1 + gap_pct / 100)
    df.iloc[i] = [op, op * 1.03, op * (1 - low_pct / 100), op * (1 + close_pct / 100)]
    return df, d


@pytest.mark.parametrize("when", ["after the close", "before the open"])
def test_trade_is_at_the_first_open_after_the_results(when):
    df, d = _bars(3, 1.5)
    t = f"{d[119]:%Y-%m-%d} 17:00:00" if when == "after the close" else f"{d[120]:%Y-%m-%d} 08:30:00"
    (day, side, ret), = G.trades(df, [t], 1.0)
    assert day == f"{d[120]:%Y-%m-%d}" and side == 1 and abs(ret - 1.5) < 1e-6
    assert G.trades(df, [f"{d[119]:%Y-%m-%d} 08:30:00"], 1.0) == []  # that day's open had no gap


def test_short_on_a_gap_down_and_the_stop_from_entry():
    df, d = _bars(-3, -2.0)
    (_, side, ret), = G.trades(df, [f"{d[119]:%Y-%m-%d} 17:00:00"], 4.0)
    assert side == -1 and abs(ret - 2.0) < 1e-6
    df, d = _bars(3, 1.5, low_pct=5)
    (_, _, ret), = G.trades(df, [f"{d[119]:%Y-%m-%d} 17:00:00"], 1.0)
    assert -3 < ret < -1  # stopped one ATR under the open
    assert G.score([("a", 1, 1.0), ("b", 1, -1.0)], 0.1)["pfnet"] == round(0.9 / 1.1, 4)
