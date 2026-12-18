"""B-1886: books 7/8/9 research families (book789.py, re-exported by main.py, UNWIRED)."""
import numpy as np
import pandas as pd

import book789 as B
import main


def _df(n=400, seed=1, intraday=False):
    rng = np.random.default_rng(seed)
    if intraday:
        idx = []
        for d in pd.bdate_range("2026-03-02", periods=n // 75 + 1):
            t0 = pd.Timestamp(d.date()).tz_localize("Asia/Kolkata") + pd.Timedelta(hours=9, minutes=15)
            idx += [t0 + pd.Timedelta(minutes=5 * q) for q in range(75)]
        idx = idx[:n]
    else:
        idx = pd.bdate_range("2024-01-01", periods=n)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.015, n)))
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"Open": o, "High": np.maximum(o, c) * 1.004, "Low": np.minimum(o, c) * 0.996, "Close": c,
                         "Volume": rng.integers(1e4, 1e6, n).astype(float)}, index=pd.DatetimeIndex(idx))


def test_main_reexports_and_unwired():
    assert main.book789_precompute is B.precompute and main.book789_stop is B.stop_price
    assert main.book789_exit_reason is B.exit_reason
    reg = getattr(main, "_STRATEGY_TAG_TO_REGISTRY_NAME", {})
    # B-1896: only registry-built wired book cells are mapped (the 1d long stage); the rest stay unwired
    assert all(k in main.BOOK_DAILY_CELLS or k in main.BOOK_BARS_CELLS for k in reg if str(k).startswith(("afml_", "am_", "ltcm_"))
               and k not in main._IDX_IP_REAL_CELLS)  # B-2043 same-as-stocks index cells: own engine


def test_tag_grammar():
    t = B.tag("afml_cusum", "mom", "long", "1d", "h", 2.0, 2.5, "trail")
    assert t == "afml_cusum__mom__long__1d__atr2d5_exittrail_h2d0_hold20__v1"
    assert len(t.split("__")) == 6


def test_stop_always_set_or_none():
    assert B.stop_price(100.0, 2.0, 1.5, "long") == 97.0
    assert B.stop_price(100.0, 2.0, 1.5, "short") == 103.0
    assert B.stop_price(100.0, 0.0, 1.5, "long") is None
    assert B.stop_price(100.0, 80.0, 4.0, "long") is None


def test_no_lookahead_every_family():
    df = _df(500)
    bench = pd.Series(np.linspace(100, 120, 500), index=df.index)
    cut = 420
    for fam, (variants, _p, pvals) in B.FAMILIES.items():
        for var in variants:
            full = B.precompute(df, "1d", fam, var, pvals[0], bench=bench)["sig"]
            part = B.precompute(df.iloc[:cut], "1d", fam, var, pvals[0], bench=bench.iloc[:cut])["sig"]
            assert (full[:cut] == part).all(), fam


def test_trail_only_tightens_and_gap_stop():
    df = _df(60)
    bars = {k: df[k].to_numpy(float) for k in ("Open", "High", "Low", "Close")}
    pre = {"xl": np.zeros(60, bool), "xs": np.zeros(60, bool), "eod": np.zeros(60, bool)}
    ep = bars["Open"][1]
    st = {"stop": ep * 0.5, "risk": ep * 0.5, "best": ep, "k_atr": ep * 0.05}
    last = st["stop"]
    for j in range(1, 59):
        r = B.exit_reason(bars, "long", 1, ep, st, 999, j, pre, "trail")
        assert st["stop"] >= last
        last = st["stop"]
        if r is not None:
            assert r[0] == "stop" and r[1] <= max(bars["Open"][j], last) + 1e-9
            break
    bars2 = {"Open": np.array([100.0, 90.0]), "High": np.array([101.0, 95.0]), "Low": np.array([99.0, 85.0]),
             "Close": np.array([100.0, 92.0])}
    st2 = {"stop": 95.0, "risk": 5.0, "best": 100.0, "k_atr": 5.0}
    assert B.exit_reason(bars2, "long", 0, 100.0, st2, 20, 1, pre, "fixed") == ("stop", 90.0)


def test_intraday_eod_flat_flags():
    df = _df(300, intraday=True)
    pre = B.precompute(df, "5m", "am_tsmom", "trend", 60)
    assert pre["eod"].sum() == 4 and pre["eod"][74]
    pre1d = B.precompute(_df(300), "1d", "am_tsmom", "trend", 60)
    assert not pre1d["eod"].any()
