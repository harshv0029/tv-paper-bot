"""B-2305 (user 2026-12-31: "UT bot alerts 1,10 / Linreg candles 11,11"): both public indicators, alone and together, on every candle size.
UT Bot: trailing stop at key x ATR(10, Wilder) from the close; Buy/Sell when the close crosses it. LinReg Candles: 11-candle regression of open and
close; signal = 11-candle average of the regressed close. A signal is traded at the next candle's open, one position at a time per symbol; the stop is
checked before the target. Usage: python3 docs/research/utbot_linreg_20261231.py --tf 15m --symbols <json> --out <json>   (needs numba)"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd
from numba import njit

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import market_history as mh  # noqa: E402

LEN = {"5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 375}
OTHER = {"index": ["^NSEI", "^NSEBANK"], "commodity": ["GC=F", "SI=F", "CL=F", "NG=F"], "currency": ["USDINR=X", "INR=X"]}
ENTRIES = ("ut", "ut_and_lin", "agree")
EXITS = ("utflip", "sigline")
STOPS = (0.5, 1.0, 1.5, 2.5, 4.0)
RULES = ("open", "1r", "1.5r", "2r", "3r", "be1r", "trail")


@njit(cache=False)
def ut(c, h, l, key, n):
    m = len(c)
    atr, tr = np.full(m, np.nan), np.zeros(m)
    for i in range(m):
        tr[i] = h[i] - l[i] if i == 0 else max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
        if i == n - 1:
            atr[i] = tr[:n].mean()
        elif i >= n:
            atr[i] = (atr[i - 1] * (n - 1) + tr[i]) / n
    t = np.zeros(m)
    sig, state = np.zeros(m, np.int8), np.zeros(m, np.int8)
    for i in range(n, m):
        p, L = t[i - 1], key * atr[i]
        if c[i] > p and c[i - 1] > p:
            t[i] = max(p, c[i] - L)
        elif c[i] < p and c[i - 1] < p:
            t[i] = min(p, c[i] + L)
        else:
            t[i] = c[i] - L if c[i] > p else c[i] + L
        state[i] = 1 if c[i] > t[i] else -1
        if i > n:
            if c[i] > t[i] and c[i - 1] <= t[i - 1]:
                sig[i] = 1
            elif c[i] < t[i] and c[i - 1] >= t[i - 1]:
                sig[i] = -1
    return atr, sig, state


def linreg(x, n):
    k = np.arange(n) - (n - 1) / 2
    w = 1 / n + k * k[-1] / (k ** 2).sum()
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        out[n - 1:] = np.convolve(x, w[::-1], "valid")
    return out


@njit(cache=False)
def walk(o, h, l, c, day, start, end, atr, ent, exi, g, k, rule, same_day, last_in, out_by):
    res, i, m = [], 0, len(c)
    while i < m - 1:
        if not ent[i] or not atr[i] > 0:
            i += 1
            continue
        j = i + 1
        if same_day and (day[j] != day[i] or start[j] > last_in or end[j] > out_by):
            i += 1
            continue
        e, r = o[j], min(k * atr[i], 0.05 * o[j] if same_day else 0.25 * o[j])
        if not e > 0:
            i += 1
            continue
        st, best, tg, px, x = e - g * r, e, 0.0, 0.0, -1
        if 1 <= rule <= 4:
            tg = e + g * r * (1.0, 1.5, 2.0, 3.0)[rule - 1]
        for x in range(j, m):
            if g * ((l[x] if g > 0 else h[x]) - st) <= 0:
                px = st if x == j else (min(o[x], st) if g > 0 else max(o[x], st))
                break
            if tg > 0 and g * ((h[x] if g > 0 else l[x]) - tg) >= 0:
                px = tg
                break
            if same_day and (x + 1 >= m or day[x + 1] != day[x] or end[x + 1] > out_by):
                px = c[x]
                break
            if exi[x] and x + 1 < m:
                x += 1
                px = o[x]
                break
            if g * (c[x] - best) > 0:
                best = c[x]
            if rule == 5 and g * (best - e) >= r:
                st = max(st, e) if g > 0 else min(st, e)
            if rule == 6:
                st = max(st, best - r) if g > 0 else min(st, best + r)
        if px <= 0:
            break
        res.append((day[j], 100 * g * (px / e - 1), float(x - j + 1)))
        i = max(x, i + 1) if not exi[max(x - 1, 0)] else max(x - 1, i + 1)
    return res


def frames(tf, syms, start):
    d = mh.load("1h" if tf == "4h" else tf, syms, start=start)
    if tf == "1d":
        d = pd.concat([d, mh.load("idx1d", sum(OTHER.values(), []), start=start)], ignore_index=True)
    out = {}
    for s, x in d.groupby(d["sym"].astype(str)):
        x = x.drop_duplicates("ts", keep="last").sort_values("ts")
        t = pd.DatetimeIndex(pd.to_datetime(x["ts"]))
        if t.tz is not None:
            t = t.tz_convert("Asia/Kolkata").tz_localize(None)
        x = pd.DataFrame({a: x[a].to_numpy(float) for a in "ohlc"}, index=t).dropna()
        if tf != "1d" and s in SESSION:
            q = x.index.hour * 60 + x.index.minute
            x = x[(q >= 555) & (q < 930)]
        if tf == "4h":
            q = (x.index.hour * 60 + x.index.minute - 555) // 240
            y = x.assign(ts=x.index).groupby([x.index.normalize(), q]).agg(o=("o", "first"), h=("h", "max"), l=("l", "min"), c=("c", "last"), ts=("ts", "first"))
            x = y.set_index("ts")
        out[s] = x[(x > 0).all(axis=1)]
    return out


SESSION = set()


def stats(rows, cost, hours):
    if not rows:
        return {"n": 0}
    a = np.array(rows)
    g, base, net = a[:, 1], a[:, 1] - .8, a[:, 1] - cost
    pf = lambda v: round(float(v[v > 0].sum() / max(-v[v < 0].sum(), 1e-9)), 3)  # noqa: E731
    d = pd.Series(net).groupby(a[:, 0]).sum().sort_values(ascending=False)
    keep = ~np.isin(a[:, 0], d.index[:3])
    return {"n": len(a), "right_pct": round(float((g > 0).mean() * 100), 1), "win_pct_traded": round(float((net > 0).mean() * 100), 1),
            "pfgross": pf(g), "pfnet": pf(base), "cost_pct": cost, "pfnet_traded": pf(net), "avg_net_pct": round(float(net.mean()), 3),
            "avg_held_candles": round(float(a[:, 2].mean()), 1), "pf_without_3_best_days": pf(net[keep]) if keep.any() else None, "days": int(len(d))}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--tf", required=True)
    p.add_argument("--symbols", required=True)
    p.add_argument("--start")
    p.add_argument("--key", type=float, default=1)
    p.add_argument("--atr", type=int, default=10)
    p.add_argument("--lin", type=int, default=11)
    p.add_argument("--sig", type=int, default=11)
    p.add_argument("--each-index", action="store_true", help="NIFTY and BANKNIFTY as groups of their own, no shares")
    p.add_argument("--quick", action="store_true", help="one stop only (2.5 ATR, no target): for settings sweeps")
    p.add_argument("--out")
    a = p.parse_args()
    syms = json.load(open(a.symbols))
    SESSION.update(syms + OTHER["index"])
    F = frames(a.tf, syms + sum(OTHER.values(), []), a.start)
    groups = {"shares": [s for s in syms if s in F], **{k: [s for s in v if s in F] for k, v in OTHER.items()}}
    if a.each_index:
        groups = {"^NSEI": ["^NSEI"], "^NSEBANK": ["^NSEBANK"]}
        F = {s: v for s, v in F.items() if s in groups}
    prep = {}
    for s, x in F.items():
        if len(x) < 60:
            continue
        o, h, l, c = (x[k].to_numpy() for k in "ohlc")
        atr, sig, state = ut(c, h, l, a.key, a.atr)
        bo, bc = linreg(o, a.lin), linreg(c, a.lin)
        sl = pd.Series(bc).rolling(a.sig).mean().to_numpy()
        start = (x.index.hour * 60 + x.index.minute).to_numpy(np.int64) if a.tf != "1d" else np.full(len(x), 555)
        end = np.minimum(start + LEN[a.tf], 930) if s in SESSION else start + LEN[a.tf]
        day = (x.index.year * 10000 + x.index.month * 100 + x.index.day).to_numpy(np.int64)
        E = {}
        for g in (1, -1):
            lin = (g * (bc - bo) > 0) & (g * (c - sl) > 0)
            both = (state == g) & lin
            E[g] = {"ut": sig == g, "ut_and_lin": (sig == g) & lin, "agree": both & ~np.r_[False, both[:-1]], "utflip": state == -g, "sigline": g * (c - sl) < 0}
        prep[s] = (o, h, l, c, day, start, end, atr, E)
    out = []
    span = [min(int(v[4][0]) for v in prep.values()), max(int(v[4][-1]) for v in prep.values())]
    for grp, names in groups.items():
        names = [s for s in names if s in prep]
        if not names:
            continue
        mcx = grp in ("commodity", "currency")
        for g in (1, -1):
            for same in ((True, False) if a.tf in ("5m", "15m", "1h") else (False,)):
                last_in, out_by = (22 * 60, 23 * 60) if mcx else (14 * 60 + 45, 15 * 60 + 15 if g > 0 else 14 * 60 + 50)
                cost = {"shares": .10 if same else (.35 if g > 0 else .05), "index": .05, "commodity": .08, "currency": .05}.get(grp, .05)
                for en in ENTRIES:
                    for ex in EXITS:
                        for k in ((2.5,) if a.quick else STOPS):
                            for ri, rn in enumerate(RULES):
                                if a.quick and ri:
                                    continue
                                rows = []
                                for s in names:
                                    o, h, l, c, day, start, end, atr, E = prep[s]
                                    rows += walk(o, h, l, c, day, start, end, atr, E[g][en], E[g][ex], g, k, ri, same, last_in, out_by)
                                out.append({"group": grp, "tf": a.tf, "side": "long" if g > 0 else "short", "hold": "same day" if same else "overnight", "entry": en,
                                            "exit": ex, "stop_atr": k, "rule": rn, **stats(rows, cost, LEN[a.tf])})
    r = {"tf": a.tf, "from": span[0], "to": span[1], "symbols": {k: len([s for s in v if s in prep]) for k, v in groups.items()},
         "settings": [a.key, a.atr, a.lin, a.sig], "rows": out}
    if a.out:
        json.dump(r, open(a.out, "w"))
    print(a.tf, r["from"], r["to"], r["symbols"], len(out), "cells")


if __name__ == "__main__":
    main()
