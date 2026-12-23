"""B-443 / B-444, the parts B-2149 does not cover: two-leg mean reversion of (a) gold and silver, Brent and WTI, NIFTY against each
sector index, NIFTY against BANKNIFTY and SENSEX, (b) NIFTY against a basket of 50 large stocks picked by a cointegration-style test
on the year before. Daily closes from the store. Hedge ratio = rolling regression of log prices (60 or 250 days, known the day
before); enter when the spread is z = 1, 1.5 or 2 rolling deviations from its mean, exit at the mean or after 61 days, stop at z + 2.
Return = both legs, weights 1 and hedge ratio, on the money in both legs. Cost per round trip: futures 0.20% (0.05% a side and leg),
0.35%, and 0.8%. Usage: python3 docs/research/spread_pairs_20261223.py OUT.json"""
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import run_on_store as ros  # noqa: E402

COSTS = (.002, .0035, .008)


def px(s):
    x = ros.bars(s, "idx1d")
    x = x["Close"] if x is not None else ros.bars(s, "1d", True)["Close"]
    return x[~x.index.duplicated() & (x > 0)]


def pf(r):
    lo = -r[r < 0].sum()
    return round(float(r[r > 0].sum() / lo), 3) if lo > 0 else None


def run(a, b, look, z0):
    d = pd.concat([np.log(a), np.log(b)], axis=1).dropna()
    y, x = d.iloc[:, 0], d.iloc[:, 1]
    vx, vy, cv, mx, my = x.rolling(look).var(), y.rolling(look).var(), y.rolling(look).cov(x), x.rolling(look).mean(), y.rolling(look).mean()
    beta = (cv / vx).clip(.1, 5)
    s = np.sqrt((vy - 2 * beta * cv + beta ** 2 * vx).clip(lower=1e-12))  # deviation of the regression residual in the window
    m = my - beta * mx
    sp = y - beta * x
    Y, X, B = y.to_numpy(), x.to_numpy(), beta.to_numpy()
    out, t, n = [], look * 2, len(Y)
    z = ((sp - m) / s).to_numpy()
    while t < n - 1:
        if not np.isfinite(z[t]) or abs(z[t]) < z0 or abs(z[t]) > z0 + 1:
            t += 1
            continue
        d_, b_, mu, sd = -np.sign(z[t]), B[t], m.iloc[t], s.iloc[t]
        for j in range(t + 1, min(n, t + 62)):
            zz = (Y[j] - b_ * X[j] - mu) / sd
            if d_ * zz >= 0 or d_ * zz < -(z0 + 2) or j == min(n, t + 62) - 1:
                break
        out.append((d.index[t].year, d_ * ((np.exp(Y[j] - Y[t]) - 1) - b_ * (np.exp(X[j] - X[t]) - 1)) / (1 + b_), j - t))
        t = j + 1
    return out


def basket(names, k):
    """50 stocks that tracked NIFTY best in the year before (smallest deviation of the log ratio), re-picked every January."""
    C = pd.DataFrame({s: px(s) for s in names}).reindex(k.index)
    r = C.pct_change(fill_method=None)
    out = pd.Series(0.0, index=k.index)
    for yr in range(2017, 2027):
        past = (k.index.year == yr - 1)
        dev = np.log(C[past]).sub(np.log(k[past]), axis=0).std().where(C[past].notna().sum() > 200)
        pick = dev.nsmallest(50).index
        out[k.index.year == yr] = r.loc[k.index.year == yr, pick].mean(axis=1).fillna(0)
    return (1 + out[out.index.year >= 2017]).cumprod()


nifty = px("^NSEI")
pairs = {"gold_silver": (px("GC=F"), px("SI=F")), "brent_wti": (px("BZ=F"), px("CL=F")), "nifty_banknifty": (nifty, px("^NSEBANK")),
         "nifty_sensex": (nifty, px("^BSESN"))}
for s in ("AUTO", "ENERGY", "FMCG", "INFRA", "IT", "METAL", "PHARMA", "PSUBANK", "REALTY"):
    pairs[f"nifty_{s.lower()}"] = (px("^CNX" + s), nifty)
big = [x if x.endswith(".NS") else x + ".NS" for x in (lambda v: v if isinstance(v, list) else v.get("symbols", list(v)))(json.load(open(os.path.join(ROOT, "docs", "nifty200_universe.json"))))]
big = [s for s in big if ros.bars(s, "1d") is not None]
k = nifty[nifty.index >= "2016-01-01"]
pairs["nifty_basket50"] = (basket(big, k), k)
res = {}
for nm, (a, b) in pairs.items():
    for look in (60, 250):
        for z0 in (1.0, 1.5, 2.0):
            t = run(a, b, look, z0)
            if not t:
                continue
            g = np.array([x[1] for x in t])
            late = np.array([x[1] for x in t if x[0] >= 2022])
            res[f"spread__{nm}__both__1d__look{look}_z{str(z0).replace('.', 'd')}__v1"] = {
                "n": len(g), "pfgross": pf(g), **{f"pfnet_{c * 100:g}pct": pf(g - c) for c in COSTS}, "avg_gross_pct": round(100 * float(g.mean()), 3),
                "avg_days": round(float(np.mean([x[2] for x in t])), 1), "since_2022": {"n": len(late), "pfnet_0.35pct": pf(late - .0035) if len(late) else None}}
json.dump({"results": res}, open(sys.argv[1], "w"), indent=0)
for t, v in sorted(res.items(), key=lambda x: -(x[1]["pfnet_0.35pct"] or 0)):
    print(t, v)
