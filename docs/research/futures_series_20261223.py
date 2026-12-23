"""Roll-aware daily futures series from the store (fno_nse 2021-2026), for the B-2118, B-2131, B-2149 to B-2153, B-2161 and B-2166 tests.
Front = the nearest contract with more than 3 calendar days left. Every day's move is measured inside one contract (against that
contract's own previous settlement), so a roll never shows up as a price change. OHLC are re-based on the joined settlement series.
build() -> {symbol: DataFrame(date, o h l c, vol, oi, doi, s1 s2 s3 (settlements), e1 e2 e3 (expiries), v2 (next-month volume), lot, bad)}"""
import numpy as np
import pandas as pd

import market_history as mh


def build(first=2021, last=2026, min_days=250):
    parts = []
    for y in range(first, last + 1):
        d = mh.load("fno_nse", None, f"{y}-01-01", f"{y}-12-31")
        d = d[d.typ.isin(["STF", "IDF"])][["date", "sym", "exp", "o", "h", "l", "c", "settle", "vol", "oi", "doi", "lot"]].copy()
        parts.append(d)
    f = pd.concat(parts)
    f["date"], f["exp"] = pd.to_datetime(f.date), pd.to_datetime(f.exp)
    f = f[(f.exp - f.date).dt.days > 3].drop_duplicates(["sym", "exp", "date"]).sort_values(["sym", "exp", "date"])
    f["ps"] = f.groupby(["sym", "exp"]).settle.shift()
    f = f.sort_values(["sym", "date", "exp"])
    f["k"] = f.groupby(["sym", "date"]).cumcount()
    tot = f.groupby(["sym", "date"]).agg(vol=("vol", "sum"), oi=("oi", "sum"), doi=("doi", "sum"))
    w = {k: f[f.k == k].set_index(["sym", "date"]) for k in (0, 1, 2)}
    x = w[0][["o", "h", "l", "c", "settle", "ps", "exp", "lot"]].rename(columns={"settle": "s1", "exp": "e1", "c": "last"}).join(tot)
    for k in (1, 2):
        x = x.join(w[k][["settle", "exp", "vol"]].rename(columns={"settle": f"s{k + 1}", "exp": f"e{k + 1}", "vol": f"v{k + 1}"}))
    out = {}
    for s, g in x.reset_index().groupby("sym"):
        if len(g) < min_days:
            continue
        g = g.reset_index(drop=True)
        r = (g.s1 / g.ps).to_numpy(float)
        g["bad"] = ~np.isfinite(r) | (np.abs(r - 1) > 0.25) | (g.o <= 0)
        r = np.where(np.isfinite(r) & (np.abs(r - 1) <= 0.25), r, 1.0)
        lev = 100 * np.cumprod(r)
        for k in "ohl":
            v = g[k].to_numpy(float)
            g[k] = np.where(v > 0, lev * v / g.s1, lev)
        g["raw"], g["c"] = g.s1, lev
        g["h"], g["l"] = g[["h", "o", "c"]].max(axis=1), g[["l", "o", "c"]].min(axis=1)
        out[s] = g
    return out
