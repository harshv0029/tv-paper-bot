"""B-2266 replay of breadth_shares.py: the live list and stop functions over the stored daily candles (adjusted), 2016 to 2026.
Fall: bought at the open, out at the stop or the close. Rise: bought at the open, out at the stop or the open after session 10.
Usage: STORE_BARS=<dir> python3 scripts/breadth_shares_replay.py --symbols <json> [--out docs/backtest_data/breadth_shares_replay_<date>.json]"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import breadth_shares as B  # noqa: E402


def load(symbols, bars):
    ix = json.load(open(f"{bars}/1d.json"))
    ts, v, adj = (np.load(f"{bars}/1d{x}.npy", mmap_mode="r") for x in ("_ts", "_v", "_adj"))
    out = {}
    for s in symbols:
        if s in ix:
            i, j = ix[s]
            x = np.array(v[i:j, :4], float) * (np.array(adj[i:j], float) / np.array(v[i:j, 3], float))[:, None]
            out[s] = pd.DataFrame(x, columns=["Open", "High", "Low", "Close"]).assign(Date=pd.to_datetime(np.array(ts[i:j])).strftime("%Y-%m-%d"))
    return out


def trades(frames):
    p = B.panel(frames)
    m = B.measures(p)
    o, h, lo, c = (p[k] for k in ("o", "h", "l", "c"))
    n = len(c)
    for i in range(n - 1):
        li = B.lists_at(m, i)
        for side in ("fall", "rise"):
            for r in li[side]:
                O, L, C = (x[r["symbol"]].to_numpy()[i + 1:i + 2 + B.HOLD] for x in (o, lo, c))
                last = 1 if side == "fall" else B.HOLD
                if len(O) < last + (side == "rise") or not np.isfinite(O).all() or not np.isfinite(C).all() or (abs(C / O[0] - 1) > .6).any():
                    continue
                st, g = B.stop_price(side, O[0], r["atr"]), None
                for k in range(last):
                    if L[k] <= st:
                        g, held = (st if k == 0 else min(st, O[k])) / O[0] - 1, k
                        break
                if g is None:
                    g, held = (C[0] if side == "fall" else O[last]) / O[0] - 1, last
                yield {"day": c.index[i + 1], "symbol": r["symbol"], "side": side, "gross": 100 * g, "stop_pct": 100 * (1 - st / O[0]),
                       "hrs": 5.9 if side == "fall" else 24.0 * 1.45 * held + 3}


def pf(x):
    x = np.asarray(x)
    return round(float(x[x > 0].sum() / max(-x[x < 0].sum(), 1e-9)), 3)


def stats(rows, cost):
    d = pd.DataFrame(rows)
    x = d["gross"] - cost
    best = x.groupby(d["day"]).mean().nlargest(3).index
    return {"n": len(d), "days": int(d["day"].nunique()), "win_pct": round(100 * float((d["gross"] > 0.8).mean()), 2), "pfgross": pf(d["gross"]),
            "pfnet": pf(d["gross"] - 0.8), "traded_cost_pct": cost, "pfnet_traded": pf(x), "win_pct_traded": round(100 * float((x > 0).mean()), 1),
            "avg_net_pct": round(float(x.mean()), 3), "pfnet_without_3_best_days": pf(x[~d["day"].isin(best)]), "stop_pct_median": round(float(d["stop_pct"].median()), 2),
            "avg_held_hrs": round(float(d["hrs"].mean()), 1), "by_year": {y: [len(g), pf(g)] for y, g in x.groupby(d["day"].str[:4])}}


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--symbols", required=True, help="json list: main.NSE_FULL_UNIVERSE without ETFs")
    a.add_argument("--out")
    a = a.parse_args()
    fr = load(json.load(open(a.symbols)), os.environ["STORE_BARS"])
    rows = list(trades(fr))
    res = {"symbols": len(fr), "first_day": min(r["day"] for r in rows), "last_day": max(r["day"] for r in rows),
           "results": {B.TAGS[s]: stats([r for r in rows if r["side"] == s], cost) for s, cost in (("fall", 0.10), ("rise", 0.8))}}
    print(json.dumps(res, indent=1))
    if a.out:
        json.dump(res, open(a.out, "w"), indent=1)
