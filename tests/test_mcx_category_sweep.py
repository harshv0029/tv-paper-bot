"""B-2023: scripts/mcx_category_sweep.py, offline on synthetic OHLCV (no network)."""
import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import mcx_category_sweep as m  # noqa: E402


def _synth(freq, periods, seed=3, start="2025-01-06", tz="UTC", vol=0.004):
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=periods, freq=freq, tz=tz)
    c = 100 * np.exp(np.cumsum(rng.normal(0, vol, periods)))
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.002, periods)))
    lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.002, periods)))
    return pd.DataFrame({"Open": o, "High": h, "Low": lo, "Close": c,
                         "Volume": rng.integers(100, 5000, periods).astype(float)}, index=idx)


def _flat_bars(idx, px=100.0):
    n = len(idx)
    return pd.DataFrame({"Open": np.full(n, px), "High": np.full(n, px + 1), "Low": np.full(n, px - 1),
                         "Close": np.full(n, px), "Volume": np.ones(n)}, index=idx)


def test_session_filter_keeps_only_mcx_session_bars():
    raw = _synth("15min", 7 * 96, start="2025-01-04", tz="America/New_York")  # includes a weekend + 24h bars
    df = m.session_filter(raw)
    assert len(df) and len(df) < len(raw)
    mins = df.index.hour * 60 + df.index.minute
    assert (mins >= 9 * 60).all() and (mins < 23 * 60 + 30).all()
    assert (df.index.weekday < 5).all()
    assert str(df["Date"].dt.tz) == "Asia/Kolkata"
    assert (df["Date"].dt.tz_localize(None).values == df.index.values).all()


def test_resample_4h_anchored_0900_ist():
    df = m.session_filter(_synth("1h", 10 * 24, start="2025-01-06"))
    four = m.resample_4h(df)
    assert set((four.index.hour * 60 + four.index.minute).unique()) <= {540, 780, 1020, 1260}
    assert four["High"].max() == pytest.approx(df["High"].max())


def test_intraday_trades_flat_by_2300_never_overnight():
    df = m.session_filter(_synth("15min", 20 * 96, start="2025-01-06"))
    flat_i, ok = m.intraday_bounds(df.index, "15m")
    o, h, lo, c = (df[x].to_numpy(float) for x in ("Open", "High", "Low", "Close"))
    a = m.atr14(df)
    day = pd.DatetimeIndex(df.index).normalize().asi8
    sig = np.arange(20, len(df) - 1, 7)  # signals all over the session, including after the cutoff
    for mode in m.MODES:
        tr = m.simulate(o, h, lo, c, a, sig, 4.0, mode, flat_i=flat_i, entry_ok=ok, day=day)
        assert tr
        for _r, i, j in tr:
            ti, tj = df.index[i], df.index[j]
            assert ti.normalize() == tj.normalize()                       # no overnight hold
            assert tj.hour * 60 + tj.minute + 15 <= 23 * 60               # exit bar ends by 23:00 IST
            assert ti.hour * 60 + ti.minute < 22 * 60 + 30                # entry before the 22:30 cutoff


def test_multiday_respects_max_hold_and_cost():
    idx = pd.date_range("2024-01-01", periods=60, freq="B")
    df = _flat_bars(idx)
    o, h, lo, c = (df[x].to_numpy(float) for x in ("Open", "High", "Low", "Close"))
    a = np.full(len(df), 2.0)
    tr = m.simulate(o, h, lo, c, a, np.array([5]), 4.0, "base", max_hold=10, cost=0.008)
    assert len(tr) == 1
    r, i, j = tr[0]
    assert (i, j) == (6, 15)
    assert r == pytest.approx(-0.008)  # flat price: the whole loss is the 0.8% round-trip cost
    s = m.stats(tr, "1d", cost=0.008)
    assert s["pfnet"] == 0.0 and s["pfgross"] is None and s["net_return_pct"] == pytest.approx(-0.8)


def test_short_mirror_and_target_exit():
    idx = pd.date_range("2024-01-01", periods=40, freq="B")
    px = np.r_[np.full(10, 100.0), np.linspace(100, 80, 30)]  # falls 20%
    df = pd.DataFrame({"Open": px, "High": px * 1.001, "Low": px * 0.999, "Close": px, "Volume": 1.0}, index=idx)
    mdf = m.mirror(df)
    assert (mdf["High"] >= mdf["Low"]).all()
    assert mdf["Close"].iloc[-1] == pytest.approx(1 / 80)
    o, h, lo, c = (mdf[x].to_numpy(float) for x in ("Open", "High", "Low", "Close"))
    a = m.atr14(mdf)
    tr = m.simulate(o, h, lo, c, a, np.array([15]), 1.0, "base", max_hold=20, cost=0.008)
    assert tr and tr[0][0] > 0  # a short on a falling market (long the mirror) wins
    r, i, j = tr[0]
    assert r == pytest.approx(df["Open"].iloc[i] / df["Close"].iloc[j] - 1 - 0.008, rel=1e-6)  # short P&L via mirror
    tt = m.simulate(o, h, lo, c, a, np.array([15]), 1.0, "t1R", max_hold=20, cost=0.008)
    assert tt[0][2] < j  # the 1R target exits earlier than the max hold


def test_tag_grammar_and_pooled_key():
    t = m.cell_tag("gap_and_go", "swing", "gc", "short", "1d", 1.5, "t1d5R")
    assert t == "gap_and_go__swing_gc__short__1d__atr1d5_t1d5r__v1"
    assert m.TAG_RE.match(t)
    assert m.pooled_key("gap_and_go", "swing", "short", "1d", 1.5, "t1d5R").replace("_pool__", "_gc__") == t
    v = m.variant_of_tag("gaps__common_fade__long__1d__atr3_nb3__v1")
    assert v == "common_fade_nb3" and "__" not in v
    for k in m.KS:
        for mode in m.MODES:
            assert m.TAG_RE.match(m.cell_tag("Weird-Fam", "x&y z", "si", "long", "4h", k, mode))


def test_pooled_pfnet_math():
    base = {"family": "f", "tf": "1d", "dir": "long", "category": "swing", "n": 5}
    cells = {"a": {**base, "sym": "gc", "pooled_key": "k", "sum_win": 3.0, "sum_loss": 2.0},
             "b": {**base, "sym": "si", "pooled_key": "k", "sum_win": 1.0, "sum_loss": 3.0},
             "c": {**base, "sym": "gc", "pooled_key": "k2", "sum_win": 2.0, "sum_loss": 2.0}}
    agg = m.pool(cells)
    assert agg["k"]["pfnet"] == pytest.approx(4.0 / 5.0) and agg["k"]["gt1"] is False and agg["k"]["n"] == 10
    assert agg["k2"]["pfnet"] == 1.0 and agg["k2"]["gt1"] is False  # strict > 1.00
    assert cells["a"]["pooled_pfnet"] == agg["k"]["pfnet"]


def test_viability_passes_registry_is_viable():
    import strategy_registry as sr
    slots = [{"name": "Slot T", "enabled": True,
              "criteria": {"pf_min": 1.2, "pf_max": 100.0, "min_trades": 10, "max_hold_hrs": 100.0}}]
    good = {"pfnet": 1.5, "pfgross": 1.9, "win_pct": 55.0, "n": 40, "avg_held_hrs": 25.0, "avg_held_bars": 4.0}
    md, reg, v1, slot = m.viability("x__y_gc__long__1d__atr1d5_base__v1", "1d", good, slots)
    assert reg is True and v1 is True and slot == "Slot T"
    assert md["pfnet"] == 1.5 and md["n_trades"] == 40 and md["avg_held_raw_unit"] == "1d bars"
    d = sr.StrategyDef(name="x", asset_class=sr.AssetClass.FUTURES, categories=(sr.TradeCategory.COMMODITY,),
                       timeframe="1d", status=sr.StrategyStatus.RESEARCH, metrics=m.registry_metrics(good, "1d"))
    assert d.is_viable() is True
    low = dict(good, pfnet=1.0)  # strict floor: 1.00 is not viable
    _md, reg2, v12, _s = m.viability("t", "1d", low, slots)
    assert reg2 is False and v12 is False
    slow = dict(good, avg_held_hrs=500.0)  # PFnet fine but the View 1 slot's max hold fails
    _md, reg3, v13, _s = m.viability("t", "1d", slow, slots)
    assert reg3 is True and v13 is False
    assert m.viability("t", "1d", dict(good, pfnet=None), slots)[:3] == (None, None, False)


def test_end_to_end_flag_family_offline():
    import main
    m.COST = main.ROUND_TRIP_COST_PCT / 100
    raw = _synth("15min", 25 * 96, start="2025-01-06", vol=0.003)
    frames = {("gc", "15m"): m.session_filter(raw), ("gc", "1d"): m.prep_daily(_synth("1D", 400, vol=0.015))}
    fams, skipped = m.build_families(main, 1)
    names = {f.name for f in fams}
    assert {"sma_crossover", "orb_breakout", "gapfade", "island", "chan_kalman_band"} <= names
    assert any(s.get("family") == "month_effect_short" for s in skipped)
    fam = next(f for f in fams if f.name == "sma_crossover")
    fam._tfs = ["15m", "1d"]
    cells, sk = m.run_sweep(frames, [fam], [], None, [], log=lambda _x: None)
    assert cells and not sk
    agg = m.pool(cells)
    summ = m.summarize(cells)
    assert summ["cells"] == len(cells) and agg
    for t, s in cells.items():
        assert m.TAG_RE.match(t)
        assert s["category"] in ("buy", "short", "swing", "swing_short")
        assert (s["tf"] == "15m") == (s["category"] in ("buy", "short"))
        assert s["registry_metrics"] is None or s["registry_metrics"]["cost_drag_pct"] == pytest.approx(0.8)
