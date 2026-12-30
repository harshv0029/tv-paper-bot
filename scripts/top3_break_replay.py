"""B-2256 dry run: the live rule functions of top3_break.py over stored 5-minute candles (STORE_BARS, see scripts/run_on_store.py).
Usage: STORE_BARS=<dir> python3 scripts/top3_break_replay.py [--out docs/backtest_data/top3_break_replay_run_<date>.json]
Entry = open of the candle after the signal (late=1: one candle later), stop first, longs out at the 15:10 open, shorts at 14:50."""
import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import top3_break as T  # noqa: E402


def load(symbols, root):
    ix = json.load(open(f"{root}/5m.json"))
    ts, v = np.load(f"{root}/5m_ts.npy", mmap_mode="r"), np.load(f"{root}/5m_v.npy", mmap_mode="r")
    out = {}
    for s in symbols:
        if s not in ix:
            continue
        a, b = ix[s][:2]
        t = np.array(ts[a:b]).astype("int64")
        t = t // 10**9 if len(t) and t[-1] > 1e17 else t          # stored times are IST
        x, days = np.array(v[a:b], float), {}
        for tt, row in zip(t, x):
            m = int(tt % 86400) // 60 - T.OPEN_MIN
            if 0 <= m < 375 and m % 5 == 0:
                days.setdefault(int(tt // 86400), {})[m // 5] = tuple(row)
        out[s] = days
    return out


def trades(data, late=0):
    alldays = sorted({d for x in data.values() for d in x})
    early = {s: {d: T.early_value(b) for d, b in x.items()} for s, x in data.items()}
    for i, d in enumerate(alldays):
        sc = {s: T.score(x[d], [early[s].get(p) for p in alldays[max(0, i - T.HIST_DAYS):i]]) for s, x in data.items() if d in x}
        for s, side in T.select(sc).items():
            day, g = data[s][d], 1 if side == "long" else -1
            sig = next((z for z in (T.signal(day, side, T.OPEN_MIN + 5 * (k + 1)) for k in range(T.RANK_BARS - 1, 75)) if z), None)
            if not sig:
                continue
            e, last = sig["bar"] + 1 + late, 71 if g > 0 else 67
            if e >= last or e not in day:
                continue
            px, r, out = day[e][0], None, last
            st = T.stop_price(px, side)
            for k in range(e, last):
                if k in day and ((day[k][2] <= st) if g > 0 else (day[k][1] >= st)):
                    fill = st if k == e else (min(st, day[k][0]) if g > 0 else max(st, day[k][0]))
                    r, out = (fill / px - 1) * g * 100, k
                    break
            if r is None:
                k = next((k for k in range(last, 75) if k in day), None)
                if k is None:
                    continue
                r = (day[k][0] / px - 1) * g * 100
            yield {"day": str(np.datetime64(d, "D")), "symbol": s, "side": side, "gross": r, "hrs": (out - e) / 12.0}


def pf(x):
    x = np.asarray(x)
    return round(float(x[x > 0].sum() / max(-x[x < 0].sum(), 1e-9)), 3)


def stats(rows):
    g = np.array([r["gross"] for r in rows])
    return {"n": len(g), "win_pct": round(100 * float(np.mean(g > 0.8)), 2), "pfgross": pf(g), "pfnet": pf(g - 0.8), "pfnet_at_0d10": pf(g - 0.10),
            "pfnet_at_0d17": pf(g - 0.17), "avg_held_hrs": round(float(np.mean([r["hrs"] for r in rows])), 3)}


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--out")
    a.add_argument("--symbols", required=True, help="json list: main.NSE_FULL_UNIVERSE without ETFs")
    a = a.parse_args()
    data = load(json.load(open(a.symbols)), os.environ["STORE_BARS"])
    res = {"symbols": len(data), "cost_base_pct": 0.8, "results": {}}
    for late in (0, 1):
        rows = list(trades(data, late))
        for side in ("long", "short"):
            res["results"][T.TAGS[side] + ("" if not late else "|one_candle_late")] = stats([r for r in rows if r["side"] == side])
        res["results"]["both" + ("" if not late else "|one_candle_late")] = stats(rows)
    res["first_day"], res["last_day"] = min(r["day"] for r in rows), max(r["day"] for r in rows)
    print(json.dumps(res, indent=1))
    if a.out:
        json.dump(res, open(a.out, "w"), indent=1)
