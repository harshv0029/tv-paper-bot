"""B-2063: O'Neil daily-signal entry-trigger cells (run 7) wired into the swing engine."""
import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import main  # noqa: E402
import oneil_research as orx  # noqa: E402
import strategy_registry as sr  # noqa: E402

TAG_A = "oneil_newhigh__first__long__1d__rs80_rsn200_trigpdhstopg2_atr4_exittgt2r_hold20__v1"


def _daily(n=320, seed=1, drift=0.002):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(drift, 0.015, n)))
    o = c * (1 + rng.normal(0, 0.003, n))
    h = np.maximum(o, c) * 1.01
    lo = np.minimum(o, c) * 0.99
    v = rng.uniform(1e5, 2e5, n)
    idx = pd.bdate_range("2024-01-01", periods=n)
    return pd.DataFrame({"Open": o, "High": h, "Low": lo, "Close": c, "Volume": v}, index=idx)


def _a_tag(kind):
    return next(t for t, c in main.B2063_CELLS.items() if c["part"] == "A" and c["entry"] == kind)


def _b_tag():
    return next(t for t, c in main.B2063_CELLS.items() if c["part"] == "B")


def test_registry_rows_wired_with_hold_and_cells_ordered():
    rows = [s for s in sr.REGISTRY if s.source == "b2063_exit_sweep.py"]
    assert len(rows) == 62 and all(s.is_wired() for s in rows)
    assert all(s.metrics.avg_held_hrs and s.metrics.avg_held_hrs > 0 for s in rows)
    assert len(main.B2063_CELLS) == 62
    assert sum(c["part"] == "A" for c in main.B2063_CELLS.values()) == 12
    import strategy_registry_b2063 as b
    rpd = [b.RET_PER_DAY[t] for t in main.B2063_CELLS]
    assert rpd == sorted(rpd, reverse=True)
    for t in main.B2063_CELLS:
        assert main._STRATEGY_TAG_TO_REGISTRY_NAME[t] == t
        assert len(t.split("__")) == 6 and t.endswith("__v1")


def test_daily_fired_matches_research_entry_signals():
    """Live b2063_daily_fired (main.oneil_signal_at, chase on today's open) == scripts/oneil_research.entry_signals."""
    cfg = orx.CFG["1d"]
    checked = 0
    for seed in (1, 2, 3):
        d = _daily(n=420, seed=seed)
        o, h, lo, c, v = (d[x].to_numpy(float, copy=True) for x in ("Open", "High", "Low", "Close", "Volume"))
        v[::7] *= 3  # volume surges so the volume test passes sometimes
        d["Volume"] = v
        sigs = orx.entry_signals(o, h, lo, c, v, np.full(len(c), np.nan), cfg)
        for fam, var, chase in (("oneil_newhigh", "first", None), ("oneil_pivot", "breakout", 0.10),
                                ("oneil_flatbase", "breakout", 0.10)):
            ref = sigs[(fam, var, "long", chase, "none")]
            cell = dict(family=fam, rsf="none", chase=chase)
            for t in range(300, len(c) - 1):
                live = main.b2063_daily_fired(d.iloc[:t + 1], cell, "X.NS", today_open=o[t + 1])
                assert live == bool(ref[t]), (fam, seed, t)
                checked += bool(ref[t])
    assert checked > 0


def test_daily_fired_fails_closed_without_open_or_rs():
    d = _daily()
    assert not main.b2063_daily_fired(d, dict(family="oneil_newhigh", rsf="none", chase=None), "X.NS", None)
    main._ONEIL_RS_PASS["1d"] = None
    assert not main.b2063_daily_fired(d, dict(family="oneil_newhigh", rsf="80", chase=None), "X.NS", 100.0)


@pytest.fixture
def fired(monkeypatch):
    monkeypatch.setattr(main, "b2063_daily_fired", lambda *a, **k: True)
    monkeypatch.setattr(main, "_add_nse_trading_days", lambda d, n: "2099-01-02")


def test_part_a_trigger_gap_skip_chase_cap_and_stop(fired):
    d = _daily()
    pdh = float(d["High"].iloc[-1])
    g2, plain = _a_tag("pdhstop_g2"), _a_tag("pdhstop")
    kw = dict(symbol="X.NS", today="2099-01-02")
    # buy-stop not reached
    assert main.b2063_daily_entry_signal(d, g2, live_px=pdh * 0.99, today_open=pdh * 0.98, today_high=pdh * 0.995, **kw) is None
    s = main.b2063_daily_entry_signal(d, g2, live_px=pdh * 1.005, today_open=pdh * 0.99, today_high=pdh * 1.006, **kw)
    assert s and 0 < s["stop_loss"] < s["entry_price"] == pytest.approx(pdh * 1.005)
    k = main.B2063_CELLS[g2]["k"]
    assert s["entry_price"] - s["stop_loss"] == pytest.approx(k * s["atr_at_entry"])
    # g2: open > 2% above PDH is skipped; plain pdhstop takes it
    assert main.b2063_daily_entry_signal(d, g2, live_px=pdh * 1.03, today_open=pdh * 1.03, today_high=pdh * 1.03, **kw) is None
    assert main.b2063_daily_entry_signal(d, plain, live_px=pdh * 1.03, today_open=pdh * 1.03, today_high=pdh * 1.03, **kw)
    # chase cap: live price more than 2% above max(open, PDH)
    assert main.b2063_daily_entry_signal(d, plain, live_px=pdh * 1.05, today_open=pdh * 1.0, today_high=pdh * 1.05, **kw) is None
    # wrong session or no open -> nothing
    assert main.b2063_daily_entry_signal(d, g2, live_px=pdh * 1.005, today_open=None, today_high=pdh * 1.006, **kw) is None
    assert main.b2063_daily_entry_signal(d, g2, live_px=pdh * 1.005, today_open=pdh, today_high=pdh * 1.006,
                                         symbol="X.NS", today="2099-01-05") is None


def _h1(day, closes, highs=None):
    times = ["09:15", "10:15", "11:15", "12:15", "13:15", "14:15", "15:15"][:len(closes)]
    highs = highs or [x * 1.002 for x in closes]
    return pd.DataFrame({"Date": [f"{day} {t}" for t in times], "Open": closes, "High": highs,
                         "Low": [x * 0.998 for x in closes], "Close": closes, "Volume": [1.0] * len(closes)})


def test_part_b_first_close_above_level_newest_bar_only():
    tag = _b_tag()
    cell = main.B2063_CELLS[tag]
    day = "2099-01-02"
    armed = {"day": day, "signal_day": "2099-01-01", "pdh": 100.0, "atr": 2.0, "tags": [tag]}
    lvl_hi = 101.0  # first-hour high
    df = _h1(day, [100.0, 99.5], highs=[lvl_hi, 99.8])
    assert main.b2063_1h_entry_signal(df, tag, armed, live_px=99.6, today=day) is None
    df = _h1(day, [100.0, 101.5], highs=[lvl_hi, 101.6])
    s = main.b2063_1h_entry_signal(df, tag, armed, live_px=101.6, today=day)
    if cell["window"] in ("c1115", "c1215", "c1530"):
        assert s and s["stop_loss"] == pytest.approx(101.6 - cell["k"] * 2.0)
    # qualifying close is no longer the newest completed bar -> window for that signal passed
    df = _h1(day, [100.0, 101.5, 101.7], highs=[lvl_hi, 101.6, 101.8])
    assert main.b2063_1h_entry_signal(df, tag, armed, live_px=101.8, today=day) is None
    # not armed for today / not first bar 09:15
    assert main.b2063_1h_entry_signal(_h1(day, [100.0, 101.5]), tag, dict(armed, day="2099-01-03"), 101.6, day) is None
    assert main.b2063_1h_entry_signal(_h1(day, [100.0, 101.5]), tag, dict(armed, tags=[]), 101.6, day) is None


def test_part_b_window_last_bar():
    day = "2099-01-02"
    tags = [t for t, c in main.B2063_CELLS.items() if c["part"] == "B" and c["window"] == "c1115" and c["entry"] == "pdh"]
    if not tags:
        pytest.skip("no c1115 pdh cell wired")
    tag = tags[0]
    armed = {"day": day, "signal_day": "2099-01-01", "pdh": 100.0, "atr": 2.0, "tags": [tag]}
    # first close above PDH only on the 11:15 bar: outside the c1115 window (last bar 10:15)
    df = _h1(day, [99.0, 99.5, 100.5])
    assert main.b2063_1h_entry_signal(df, tag, armed, live_px=100.6, today=day) is None
    df = _h1(day, [99.0, 100.5])
    assert main.b2063_1h_entry_signal(df, tag, armed, live_px=100.6, today=day)


def test_exit_replays_book789_exit_reason():
    tag = next(t for t, c in main.B2063_CELLS.items() if c["exit"] == "fixed")
    hold = main.B2063_CELLS[tag]["hold"]
    d = _daily(n=60, drift=0.0).reset_index().rename(columns={"index": "Date"})
    d["Date"] = d["Date"].dt.strftime("%Y-%m-%d")
    entry_day = d["Date"].iloc[30]
    ep = float(d["Close"].iloc[30])
    # stop far below: no stop; held bars 30..59 = 30 >= hold 20 -> time exit
    r, _m = main.b2063_exit_reason(d, tag, entry_day, ep, ep * 0.5, ep * 0.1, ep)
    assert r == "book_max_hold_timeout" if hold <= 30 else r is None
    # stop just under the next bar's low -> stop
    stop = float(d["Low"].iloc[31]) + 0.01
    r, _m = main.b2063_exit_reason(d, tag, entry_day, max(ep, stop + 1), stop, 1.0, ep)
    assert r == "book_stop_hit"
    # forming bar: live price through the stop
    r, _m = main.b2063_exit_reason(d.iloc[:31], tag, d["Date"].iloc[30], ep, ep * 0.9, 1.0, ep, live_px=ep * 0.89)
    assert r == "book_stop_hit"
