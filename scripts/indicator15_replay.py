"""B-2281 replay of indicator15.py: its own series(), sell(), buy(), sell_mcx() and stop_price() over the stored 15-minute candles of the shared store.
A signal candle is bought or sold at the next candle's open; the stop is checked before the target in every candle; shares are out at the 14:30 candle's
close (the short engine is flat from 14:50), buys at 15:00, indexes at the 15:00 candle's close. All days together; the two parts are information only.
Usage: python3 scripts/indicator15_replay.py --symbols <json list> --start 2026-09-24 --out docs/backtest_data/indicator15_replay_<date>.json"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import indicator15 as I  # noqa: E402
import market_history as mh  # noqa: E402


def frames(syms, start):
    d = mh.load("15m", syms, start=start)
    out = {}
    for s, g in d.groupby(d["sym"].astype(str)):
        g = g.assign(Date=pd.to_datetime(g["ts"])).drop_duplicates("Date", keep="last").sort_values("Date")
        out[s] = g.rename(columns={"o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"})
    return out


def walk(d, sig, side, dist, target, out_min):
    """[(day, gross %, hours)] of one symbol; one position at a time. sig = candle times, dist = stop distance at each."""
    g, res, free = 1 if side == "long" else -1, [], None
    O, H, L, C = (d[k].to_numpy() for k in ("Open", "High", "Low", "Close"))
    day, mins, pos = d.index.strftime("%Y-%m-%d"), d.index.hour * 60 + d.index.minute, {t: i for i, t in enumerate(d.index)}
    for t, r in zip(sig, dist):
        i = pos[t] + 1
        if free is not None and t < free or i >= len(d) or day[i] != day[i - 1] or mins[i] > out_min:
            continue
        e = O[i]
        r = min(r, .05 * e)
        st, tg, px = e - g * r, e + g * r, None
        for k in range(i, len(d)):
            if day[k] != day[i]:
                k -= 1
                px = C[k]
                break
            if (L[k] <= st) if g > 0 else (H[k] >= st):
                px = (min if g > 0 else max)(O[k], st) if k > i else st
                break
            if target and ((H[k] >= tg) if g > 0 else (L[k] <= tg)):
                px = tg
                break
            if mins[k] >= out_min:
                px = C[k]
                break
        if px is None:
            continue
        free = d.index[k]
        res.append((day[i], 100 * g * (px / e - 1), (k - i + 1) * .25))
    return res


def stats(rows, cost, split):
    n = len(rows)
    if not n:
        return {"n": 0}
    x = pd.DataFrame(rows, columns=["day", "g", "h"])
    pf = lambda v: round(float(v[v > 0].sum() / max(-v[v < 0].sum(), 1e-9)), 3)  # noqa: E731
    net, base = x.g - cost, x.g - .8
    days = net.groupby(x.day).sum().sort_values(ascending=False)
    return {"n": n, "days": x.day.nunique(), "win_pct": round(float((base > 0).mean() * 100), 2), "win_pct_traded": round(float((net > 0).mean() * 100), 2),
            "right_pct": round(float((x.g > 0).mean() * 100), 2), "pfgross": pf(x.g), "pfnet": pf(base), "traded_cost_pct": cost, "pfnet_traded": pf(net),
            "avg_net_pct": round(float(net.mean()), 3), "avg_held_hrs": round(float(x.h.mean()), 2), "sum_win": round(float(base[base > 0].sum()), 3),
            "sum_loss": round(float(-base[base < 0].sum()), 3), "pfnet_without_3_best_days": pf(net[~x.day.isin(days.index[:3])]),
            "older_part": pf(net[x.day < split]) if (x.day < split).any() else None, "newer_part": pf(net[x.day >= split]) if (x.day >= split).any() else None,
            "first_day": x.day.min(), "last_day": x.day.max()}


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--symbols", required=True)
    a.add_argument("--start", default="2026-09-24")
    a.add_argument("--end", default="2026-12-30")
    a.add_argument("--out")
    a = a.parse_args()
    syms = json.load(open(a.symbols))
    F = {k: v[v.Date.dt.strftime("%Y-%m-%d") <= a.end] for k, v in frames(syms + ["^NSEI", "^NSEBANK", *I.MCX], a.start).items()}
    D = {s: I._frame(F[s], 555, 930) for s in F if s not in I.MCX}
    X = {s: I.series(F[s], use_volume=not s.startswith("^")) for s in D}
    stocks = [s for s in syms if s in X]
    move = pd.DataFrame({s: X[s]["move"] for s in stocks})
    down, nm = -np.sign(move).mean(axis=1), X["^NSEI"]["move"]
    split = "2026-11-23"
    R = {I.T_SELL: [], I.T_BUY: [], I.T_MCX: [], "index": []}

    def sells(s):
        x = X[s].join(down.rename("dn")).join(nm.rename("nm"))
        x = x[(x.votes <= -4) & x["min"].between(I.SELL_FROM, I.SELL_TO)].dropna(subset=["dn", "nm"])
        return x[[I.sell(r, r["nm"], r["dn"]) for _, r in x.iterrows()]] if len(x) else x
    for s in stocks:
        x = sells(s)
        R[I.T_SELL] += walk(D[s], x.index, "short", 2 * x.atr, True, 14 * 60 + 30)
        y = X[s][X[s].z < -2]
        y = y[[I.buy(r) for _, r in y.iterrows()]] if len(y) else y
        R[I.T_BUY] += walk(D[s], y.index, "long", 2 * y.atr, True, 14 * 60 + 45)
    per = {}
    for s in ("^NSEI", "^NSEBANK"):
        x = sells(s)
        x = x[~x.index.normalize().duplicated()]              # the first signal of a day, as View 8 trades it
        for st in (.25, .35, .45, .6, .9):
            w = walk(D[s], x.index, "short", D[s]["Close"].reindex(x.index) * st / 100, False, 15 * 60)
            per.setdefault(st, []).extend(w)
            per[f"{s} {st}"] = w
    R["index"] = per[.45]
    for s in I.MCX:
        x = I.series(F[s], 540, 1410)
        x = x[[I.sell_mcx(r) for _, r in x.iterrows()]]
        R[I.T_MCX] += walk(I._frame(F[s], 540, 1410), x.index, "short", 4 * x.atr, False, 22 * 60 + 45)
    cost = {I.T_SELL: .10, I.T_BUY: .10, I.T_MCX: .08, "index": .05}
    out = {"symbols": len(stocks), "start": a.start, "end": a.end, "results": {k: stats(v, cost[k], split) for k, v in R.items()},
           "index_stop_sweep": {str(k): stats(v, .05, split) for k, v in per.items()}}
    print(json.dumps(out["results"], indent=1))
    print({k: (v.get("n"), v.get("pfnet_traded"), v.get("win_pct_traded")) for k, v in out["index_stop_sweep"].items()})
    if a.out:
        json.dump(out, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
