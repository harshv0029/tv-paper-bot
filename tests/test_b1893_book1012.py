"""B-1893: books 10/11/12 research families (book1012.py, re-exported by main.py, UNWIRED)."""
import numpy as np
import pandas as pd

import book1012 as B
import main


def _df(n=900, seed=3, intraday=False, spikes=True):
    rng = np.random.default_rng(seed)
    if intraday:
        idx = []
        for d in pd.bdate_range("2026-01-05", periods=n // 75 + 1):
            t0 = pd.Timestamp(d.date()).tz_localize("Asia/Kolkata") + pd.Timedelta(hours=9, minutes=15)
            idx += [t0 + pd.Timedelta(minutes=5 * q) for q in range(75)]
        idx = idx[:n]
    else:
        idx = pd.bdate_range("2022-01-03", periods=n)
    b = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    c = b * np.exp(np.cumsum(rng.normal(0, 0.012, n)) * 0.3) * (1 + rng.normal(0, 0.004, n))
    ramp = np.zeros(max(n, 1000))  # a hype run-up (+80%) that rolls over, then a slump that recovers
    ramp[300:450] = np.linspace(0, np.log(1.8), 150)
    ramp[450:600] = np.linspace(np.log(1.8), 0, 150)
    ramp[700:850] = np.linspace(0, np.log(0.4), 150)
    ramp[850:1000] = np.linspace(np.log(0.4), 0, 150)
    c = c * np.exp(ramp[:n])
    o = np.r_[c[0], c[:-1]] * (1 + rng.normal(0, 0.006, n))
    vol = rng.integers(1e4, 1e5, n).astype(float)
    hi, lo = np.maximum(o, c) * 1.004, np.minimum(o, c) * 0.996
    if spikes:
        for i in range(60, n, 37):  # recovered flash-crash bars on heavy volume
            lo[i] = c[i - 1] * 0.85
            vol[i] *= 8
            c[i] = max(c[i], (hi[i] + lo[i]) / 2 * 1.01)
            hi[i] = max(hi[i], c[i])
        for i in range(70, n, 41):  # crash bars that close at the low (momentum variant)
            c[i] = lo[i] = c[i - 1] * 0.85
            vol[i] *= 8
        for i in range(80, n, 53):  # absorption bars: heavy volume on a tiny range
            hi[i], lo[i], o[i] = c[i] * 1.0005, c[i] * 0.9995, c[i]
            vol[i] *= 10
    df = pd.DataFrame({"Open": o, "High": hi, "Low": lo, "Close": c, "Volume": vol}, index=pd.DatetimeIndex(idx))
    return df, pd.Series(b, index=df.index)


def test_main_reexport_and_unwired():
    assert main.book1012_precompute is B.precompute
    reg = getattr(main, "_STRATEGY_TAG_TO_REGISTRY_NAME", {})
    # B-1896: only registry-built wired book cells are mapped (the 1d long stage)
    assert all(k in main.BOOK_DAILY_CELLS or k in main.BOOK_BARS_CELLS for k in reg if str(k).startswith(("dp_", "ein_", "chan2_"))
               and k not in main._IDX_IP_REAL_CELLS)  # B-2043 same-as-stocks index cells: own engine
    assert B.stop_price is main.book789_stop and B.exit_reason is main.book789_exit_reason


def test_grid_size_and_tag_grammar():
    n_var = sum(len(v[0]) for v in B.FAMILIES.values())
    assert n_var * 2 * 2 * len(B.ATR_KS) * len(B.EXITS) == 612
    t = B.tag("dp_flash_fade", "rev", "long", "1d", "k", 2.0, 2.5, "trail")
    assert t == "dp_flash_fade__rev__long__1d__atr2d5_exittrail_hold20_k2d0__v1"


def test_no_lookahead_every_family():
    for intraday, tf in ((False, "1d"), (True, "5m")):
        df, bench = _df(900, intraday=intraday)
        cut = 760
        for fam, (variants, _p, pvals) in B.FAMILIES.items():
            for var in variants:
                for pv in pvals:
                    full = B.precompute(df, tf, fam, var, pv, bench=bench)
                    part = B.precompute(df.iloc[:cut], tf, fam, var, pv, bench=bench.iloc[:cut])
                    assert (full["sig"][:cut] == part["sig"]).all(), (fam, var, tf)
                    assert (full["xl"][:cut] == part["xl"]).all() and (full["xs"][:cut] == part["xs"]).all(), fam


def test_every_family_can_fire():
    fired = set()
    for intraday, tf in ((False, "1d"), (True, "5m")):
        for seed in (3, 4):
            df, bench = _df(1500, seed=seed, intraday=intraday)
            for fam, (variants, _p, pvals) in B.FAMILIES.items():
                for var in variants:
                    if np.abs(B.precompute(df, tf, fam, var, pvals[0], bench=bench)["sig"]).sum() > 0:
                        fired.add((fam, var))
    want = {(f, v) for f, (vs, _p, _pv) in B.FAMILIES.items() for v in vs}
    assert want - fired == set()


def test_session_shift_daily_has_no_signals_and_eod_flags():
    df, bench = _df(400)
    assert not B.precompute(df, "1d", "dp_session_shift", "mom", 0.75)["sig"].any()
    dfi, _ = _df(300, intraday=True)
    pre = B.precompute(dfi, "5m", "chan2_signed_volume_flow", "tick", 6)
    assert pre["eod"].sum() == 4 and pre["eod"][74]
