"""B-2267 / B-2268 / B-2269 replay of market_day.py: its own event, pick and stop functions over the stored candles.
live events   hourly candles Jan-2024 to Dec-2026: judged on the hourly closes 10:15 to 13:15, entered at the next candle's open, out 15:15.
daily events  daily candles: stocks 2016 to 2026, NIFTY / BANKNIFTY 2008 to 2026, entered at the next open; and once more on hourly candles at 10:15
              ("late"), because a gain that exists only in the opening print cannot be traded.
Usage: STORE_BARS=<dir> python3 scripts/market_day_replay.py --symbols <json> [--out docs/backtest_data/market_day_replay_<date>.json]"""
import argparse
import json
import math
import os
import sys

import numpy as np
import pandas as pd

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."), os.path.dirname(os.path.abspath(__file__))]
import breadth_shares as B  # noqa: E402
import breadth_shares_replay as R  # noqa: E402
import market_day as M  # noqa: E402

INDEX = {t: r for t, r in M.INDEX.items() if r["event"] != M.IND15}     # B-2281 has its own replay: scripts/indicator15_replay.py
COST = {"day": 0.10, "swing": 0.8, "index": 0.05}


def raw(name, symbols, bars):
    ix = json.load(open(f"{bars}/{name}.json"))
    ts, v = (np.load(f"{bars}/{name}{x}.npy", mmap_mode="r") for x in ("_ts", "_v"))
    out = {}
    for s in symbols:
        if s in ix:
            i, j = ix[s]
            d = pd.DataFrame(np.array(v[i:j, :4], float), index=pd.to_datetime(np.array(ts[i:j])), columns=list("ohlc"))
            out[s] = d[~d.index.duplicated()].dropna()
    return {k: pd.DataFrame({s: d[k] for s, d in out.items()}).sort_index() for k in "ohlc"}


def walk(side, e, st, o, h, lo, c):
    """Gross % of one trade over its candles (arrays), stop checked in every one."""
    g = 1 if side == "long" else -1
    for k in range(len(c)):
        if (lo[k] <= st) if g > 0 else (h[k] >= st):
            px = st if k == 0 else (min if g > 0 else max)(st, o[k])
            return 100 * g * (px / e - 1)
    return 100 * g * (c[-1] / e - 1)


def run(symbols, bars):
    p = B.panel(R.load(symbols, bars))
    m = B.measures(p)
    days, col = list(m["n"].index), {s: k for k, s in enumerate(p["c"].columns)}
    pos = {d: k for k, d in enumerate(days)}
    D = {k: p[k].to_numpy() for k in "ohlc"}
    atr, close = m["atr"].to_numpy(), D["c"]
    idx = raw("idx1d", ["^NSEI", "^NSEBANK", "^INDIAVIX"], bars)
    idx = {k: x.assign(day=x.index.strftime("%Y-%m-%d")).drop_duplicates("day").set_index("day").dropna() for k, x in idx.items()}
    H, X = raw("1h", symbols, bars), raw("1h", ["^NSEI", "^NSEBANK"], bars)
    t = H["c"].index
    hd, hm = t.strftime("%Y-%m-%d"), t.hour * 60 + t.minute
    H = {k: x.reindex(columns=p["c"].columns).to_numpy() for k, x in H.items()}
    X = {k: x.reindex(t).ffill().to_numpy() for k, x in X.items()}
    bar = {}
    for k, d in enumerate(hd):
        bar.setdefault(d, []).append(k)
    out = {}

    def add(tag, day, gross, hrs):
        if gross == gross and abs(gross) < 60:
            out.setdefault(tag, []).append({"day": day, "gross": gross, "hrs": hrs, "stop_pct": 0.0})
    hdays = list(bar)
    # ---- live events
    for q in range(1, len(hdays)):
        d, prev, w = hdays[q], bar[hdays[q - 1]][-1], bar[hdays[q]]
        i = pos.get(hdays[q - 1])
        if i is None or i < 20 or len(w) < 6:
            continue
        nh = np.nanmax(X["h"][bar[hdays[q - 1]], 0])
        seen = set()
        for z in w[:-1]:
            if hm[z] + 60 not in M.HOURS:
                continue
            mv = H["c"][z] / H["c"][prev] - 1
            ok = {s: float(mv[k]) for s, k in col.items() if mv[k] == mv[k] and abs(mv[k]) < B.MOVE_MAX and atr[i, k] > 0 and H["o"][z + 1, k] > 0}
            ev = M.events_live(ok, X["c"][z, 0], X["c"][prev, 0], nh) - seen
            seen |= ev
            ww = [k for k in w if k > z and hm[k] + 60 <= 915]
            if not ev or not ww:
                continue
            for tag, r in M.SHARES.items():
                for s in (M.pick(ok, r["pick"]) if r["event"] in ev else ()):
                    k = col[s]
                    e = H["o"][ww[0], k]
                    a = atr[i, k] / close[i, k] * H["c"][prev, k]
                    add(tag, d, walk(r["side"], e, M.stop_price(r, e, a), *(H[c][ww, k] for c in "ohlc")), len(ww))
            for tag, r in INDEX.items():
                if r["event"] in ev:
                    k = 0 if r["u"] == "NIFTY" else 1
                    last = ww if not r["hold"] else ([y for y in range(ww[0], bar[hdays[q + r["hold"] - 1]][-1] + 1)] if q + r["hold"] - 1 < len(hdays) else [])
                    if last:
                        e = X["o"][ww[0], k]
                        add(tag, d, walk("long" if r["side"] > 0 else "short", e, e * (1 - r["side"] * r["stop"] / 100), *(X[c][last, k] for c in "ohlc")),
                            len(ww) if not r["hold"] else 24.0 * 1.45 * (r["hold"] - 1) + 5)
    # ---- daily events
    n, v = idx["c"]["^NSEI"], idx["c"]["^INDIAVIX"]
    for i in range(4, len(n) - 1):
        ev = M.events_daily(n.iloc[i - 3:i + 1].tolist(), v.iloc[i - 3:i + 1].tolist())
        if not ev:
            continue
        for tag, r in INDEX.items():
            if r["event"] in ev and i + max(r["hold"], 1) < len(n):
                s = M.INDEX_OF[r["u"]]
                x = [idx[k][s].to_numpy()[i + 1:i + 1 + max(r["hold"], 1)] for k in "ohlc"]
                add(tag, n.index[i + 1], walk("long" if r["side"] > 0 else "short", x[0][0], x[0][0] * (1 - r["side"] * r["stop"] / 100), *x),
                    5.9 if not r["hold"] else 24.0 * 1.45 * (r["hold"] - 1) + 6)
        j = pos.get(n.index[i])
        if j is None or j < 20 or j + 11 >= len(days):
            continue
        mv = {s: float(close[j, k] / close[j - 1, k] - 1) for s, k in col.items() if close[j, k] > 0 and close[j - 1, k] > 0 and atr[j, k] > 0}
        for tag, r in (*M.SHARES.items(), *M.SWINGS.items()):
            for s in (M.pick(mv, r["pick"]) if r["event"] in ev else ()):
                k, hold = col[s], r.get("hold", 1)
                x = [D[c][j + 1:j + 1 + hold, k] for c in "ohlc"]
                if not np.isfinite(np.array(x)).all():
                    continue
                st = M.stop_price(r, x[0][0], atr[j, k], capped=tag in M.SHARES)
                add(tag, days[j + 1], walk(r["side"], x[0][0], st, *x), 5.6 if hold == 1 else 24.0 * 1.4 * hold)  # sold the morning after its last session
                w = bar.get(days[j + 1])
                if tag in M.SHARES and w and len(w) >= 6 and H["o"][w[1], k] > 0:
                    e, ww = H["o"][w[1], k], [y for y in w[1:] if hm[y] + 60 <= 915]
                    add(tag + "|late", days[j + 1], walk(r["side"], e, M.stop_price(r, e, atr[j, k] / close[j, k] * e), *(H[c][ww, k] for c in "ohlc")), 5)
    return out


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--symbols", required=True)
    a.add_argument("--out")
    a = a.parse_args()
    got = run(json.load(open(a.symbols)), os.environ["STORE_BARS"])
    res = {"results": {}}
    for tag in (*M.SHARES, *M.SWINGS, *INDEX):
        c = COST["index" if tag in M.INDEX else "swing" if tag in M.SWINGS else "day"]
        for t in (tag, tag + "|late"):
            if got.get(t):
                r = res["results"][t] = R.stats(got[t], c)
                r["first_day"], r["last_day"] = min(x["day"] for x in got[t]), max(x["day"] for x in got[t])
                r.pop("stop_pct_median")
                print(f"{t[:66]:66s} n {r['n']:4d} days {r['days']:3d} PF {r['pfnet_traded']:.2f} (at 0.8% {r['pfnet']:.2f}) wo3 {r['pfnet_without_3_best_days']:.2f} "
                      f"avg {r['avg_net_pct']:.2f}% win {r['win_pct_traded']:.0f}%", {y: v[1] for y, v in r["by_year"].items() if int(y) >= 2020})
    assert all(math.isfinite(r["pfnet"]) for r in res["results"].values())
    if a.out:
        json.dump(res, open(a.out, "w"), indent=1)
