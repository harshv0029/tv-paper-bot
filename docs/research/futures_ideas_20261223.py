"""B-2118 / B-2131 Herrick Payoff Index, B-2153 opening-gap momentum on index futures, B-2166 index future far under its normal premium.
Daily (and weekly for the payoff index) on the joined futures series, next-open entry, the bot's stops and exits, 0.35% cost
(0.10% is the bare futures cost; the gross PFnet is kept as well). usage: python3 docs/research/futures_ideas_20261223.py fut.pkl out.json"""
import json
import os
import pickle
import sys
from types import SimpleNamespace

import numpy as np
import pandas as pd

sys.path[:0] = [os.getcwd(), os.path.join(os.getcwd(), "scripts")]
import book_ideas_daily as D  # noqa: E402
import idea_replay as I  # noqa: E402
import store_replay as R  # noqa: E402
import unwired_rules as U  # noqa: E402

INDEX = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50")


def weekly(g):
    x = g.assign(w=g.date.dt.to_period("W-FRI")).groupby("w").agg(date=("date", "last"), o=("o", "first"), h=("h", "max"), l=("l", "min"), c=("c", "last"),
                                                                 vol=("vol", "sum"), oi=("oi", "last"), bad=("bad", "max"))
    return x.reset_index(drop=True)


def joined(series, split="2024-01-01"):
    """R.score's table and one namespace per symbol."""
    part, base, xs = {}, 0, []
    for q, (s, g) in enumerate(series.items()):
        x = SimpleNamespace(**{k: g[k].to_numpy(float) for k in "ohlc"}, v=g.vol.to_numpy(float), oi=g.oi.to_numpy(float), n=len(g), base=base, sym=s, g=g)
        x.atr = U.atr14(x.h, x.l, x.c)
        z = np.zeros(x.n, bool)
        for k, v in {**{k: getattr(x, k) for k in "ohlc"}, "atr": x.atr, "bad": g.bad.to_numpy(bool), "tv": np.full(x.n, 99.0), "year": g.date.dt.year,
                     "late": g.date >= split, "end": np.full(x.n, base + x.n - 1), "start": np.full(x.n, base), "sym": np.full(x.n, q), "eod": z, "xl": z, "xs": z}.items():
            part.setdefault(k, []).append(np.asarray(v))
        base += x.n
        xs.append(x)
    b = {k: np.concatenate(v) for k, v in part.items()}
    b.update({"n" + k: -b[k] for k in "ohlc"})
    return b, xs


def hpi(x, s, use_oi=True):
    m = (x.h + x.l) / 2
    dm = np.r_[0, np.diff(m)]
    i, g = np.abs(np.r_[0, np.diff(x.oi)]), np.fmin(x.oi, np.r_[x.oi[0], x.oi[:-1]])
    k = dm * x.v * (1 + np.sign(dm) * np.clip(2 * i / np.where(g > 0, g, np.nan), 0, 2) * use_oi)
    return pd.Series(np.nan_to_num(k)).ewm(alpha=s, adjust=False).mean().to_numpy()


def payoff(x):
    out = {}
    for s in (0.1, 0.2):
        t = f"s{str(s).replace('.', 'd')}"
        for name, z in (("oi", hpi(x, s)), ("nooi", hpi(x, s, False))):
            warm = np.arange(x.n) > 40
            up, dn = z > 0, z < 0
            out["herrick", "zero", f"f{name}_{t}"] = (D.fresh(up) & warm, 1), (D.fresh(dn) & warm, -1)
            div = []
            for way, low, pz in ((1, x.l, z), (-1, -x.h, -z)):
                p = D.pivots(low, 5, False)
                a = np.zeros(x.n, bool)
                for i, j in zip(p[:-1], p[1:]):
                    if low[j] < low[i] and pz[j] > pz[i] and j + 5 < x.n and j - i <= 60:
                        a[j + 5] = True
                div.append((a & warm, way))
            out["herrick", "divergence", f"f{name}_{t}"] = tuple(div)
            tl = []
            for way, y in ((1, z), (-1, -z)):
                ph = D.pivots(y, 5)
                a, b = D.last_known(ph, 5, x.n), D.last_known(ph, 5, x.n, 1)
                with np.errstate(invalid="ignore", divide="ignore"):
                    line = y[a] + (y[a] - y[b]) / (a - b) * (np.arange(x.n) - a)
                    tl.append((D.fresh((b >= 0) & (y[a] < y[b]) & (y > line)) & warm, way))
            out["herrick", "tlbreak", f"f{name}_{t}"] = tuple(tl)
    lows = []
    for way, low in ((1, x.l), (-1, -x.h)):
        p = D.pivots(low, 5, False)
        a = np.zeros(x.n, bool)
        for i, j in zip(p[:-1], p[1:]):
            if low[j] < low[i] and j + 5 < x.n and j - i <= 60:
                a[j + 5] = True
        lows.append((a, way))
    out["herrick", "divergence", "fprice"] = tuple(lows)
    return out


def run(series, tf, hold, cost, rules):
    b, xs = joined(series)
    sigs = {}
    for x in xs:
        for key, sides in rules(x).items():
            for s, way in sides:
                i = np.flatnonzero(s)
                i = i[i < x.n - 2]
                if len(i):
                    sigs.setdefault(key, []).append((x.base + i, np.full(len(i), way)))
    acc = I.score_all(b, sigs, tf, hold, cost=cost, say=lambda *a, **k: None)
    return R.summary(acc, tf)


def main(pkl, out):
    fut = pickle.load(open(pkl, "rb"))
    idx, stk = {s: g for s, g in fut.items() if s in INDEX}, {s: g for s, g in fut.items() if s not in INDEX}
    res = {}
    for name, ser in (("index", idx), ("stock", stk)):
        for cost in (0.10, 0.35):
            res[f"herrick_{name}_1d_{cost}"] = run(ser, "1d", 20, cost, payoff)
        res[f"herrick_{name}_1w_0.35"] = run({s: weekly(g) for s, g in ser.items()}, "1w", 8, 0.35, payoff)
    meta = {"cost": "in the run name", "from": "2021-01", "to": str(max(g.date.max() for g in fut.values()))[:10], "oos_from": "2024-01-01", "futures": len(fut)}
    json.dump({"meta": meta, "runs": res}, open(out, "w"))


if __name__ == "__main__":
    main(*sys.argv[1:3])
