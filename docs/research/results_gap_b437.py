"""B-437 (Chan, Algorithmic Trading, example 7.2): drift on the day after quarterly results. The first open after the results is
compared with the close before it: a gap up of half a normal gap (standard deviation of the last 90 overnight moves) is bought at that
open, a gap down is sold short, both closed at the same day's close. The stop is there from entry: k x ATR 14 of the day before.
Shares both ways at 0.10% (same-day product) and 0.80%.   usage: STORE_BARS=.. python3 docs/research/results_gap_b437.py results_dates.json.gz out.json
Waits for the dates: scripts/officer_exits_collect.py --what results (evening job, back to Jan-2021)."""
import gzip
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path[:0] = [os.getcwd(), os.path.join(os.getcwd(), "scripts")]
STOPS, NEED = (0.5, 1.0, 1.5, 2.5, 4.0), 0.5


def trades(df, times, k, need=NEED):
    """[(day, side, gross % of one trade)] for one stock: daily bars (index = day) and its results times (IST text)."""
    import unwired_rules as U
    o, h, lo, c = (df[x].to_numpy(float) for x in ("Open", "High", "Low", "Close"))
    atr = U.atr14(h, lo, c)
    gap = np.r_[np.nan, o[1:] / c[:-1] - 1]
    sd = pd.Series(gap).rolling(90).std().shift(1).to_numpy()
    opens, out = pd.DatetimeIndex(df.index) + pd.Timedelta(hours=9, minutes=15), []
    for i in sorted({int(opens.searchsorted(pd.Timestamp(t), side="right")) for t in times}):
        if not 91 <= i < len(c) or not np.isfinite(sd[i]) or abs(gap[i]) < need * sd[i]:
            continue
        side = 1 if gap[i] > 0 else -1
        stop = o[i] - side * k * atr[i - 1]
        hit = lo[i] <= stop if side > 0 else h[i] >= stop
        px = stop if hit else c[i]
        out.append((str(df.index[i])[:10], side, 100 * side * (px / o[i] - 1)))
    return out


def score(rows, cost):
    x = np.array([r[2] for r in rows]) - cost
    loss = -x[x < 0].sum()
    return {"n": len(x), "pfnet": round(float(x[x > 0].sum() / loss), 4) if loss else None, "avg_net_pct": round(float(x.mean()), 4) if len(x) else None}


def main(events, out):
    import main as m
    import run_on_store as ROS
    by = {}
    for r in json.load(gzip.open(events, "rt"))["items"]:
        by.setdefault(r["symbol"] + ".NS", []).append(r["ist"])
    res = {}
    for k in STOPS:
        rows = []
        for s in sorted(set(m._load_nse_universe_from_file()) & set(by)):
            g = ROS.bars(s, "1d")
            if g is not None and len(g) > 120:
                rows += trades(g.dropna(), by[s], k)
        for side, name in ((1, "long"), (-1, "short")):
            for cost in (0.10, 0.80):
                sel = [r for r in rows if r[1] == side]
                half = sorted(r[0] for r in sel)[len(sel) // 2] if sel else ""
                res[f"chan_pead__gap__{name}__1d__atr{str(k).replace('.', 'd')}_need0d5_exitclose__v1|{cost}"] = {
                    **score(sel, cost), "early": score([r for r in sel if r[0] < half], cost)["pfnet"], "late": score([r for r in sel if r[0] >= half], cost)["pfnet"]}
    json.dump(res, open(out, "w"), indent=0)
    for k, v in res.items():
        print(k, v)


if __name__ == "__main__":
    main(*sys.argv[1:3])
