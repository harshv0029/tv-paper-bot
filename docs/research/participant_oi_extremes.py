"""B-754 / B-2129 (Murphy, commitments of traders): do NIFTY and BANKNIFTY follow the foreign funds and brokers when their net index-futures
position is at an extreme and the clients stand on the other side? Position = net contracts / (long + short) of that group, ranked over the
last 250 days. Buy at the next open when the rank is in the top tenth (sell short: bottom tenth), first day of the extreme only.
Rules: fii, pro, fii + pro; each with and without "clients at the opposite tenth"; and the mirror (against them) as the control.
Bot's stops and exits (book789: 5 stop widths x 11 exits), one position at a time, hold up to 20 days, 0.8% cost, halves split 2023-01-01.
Needs 300 stored days. usage: python3 docs/research/participant_oi_extremes.py participant_oi_history.json.gz out.json"""
import gzip
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path[:0] = [os.getcwd(), os.path.join(os.getcwd(), "scripts")]
WINDOW, HOLD, EDGE = 250, 20, 0.10


def ranks(days):
    d = pd.DataFrame.from_dict(days, orient="index").sort_index()
    d.index = pd.to_datetime(d.index)
    out = {}
    for w in ("fii", "pro", "client"):
        lo, sh = d[f"{w}_fut_idx_long"].astype(float), d[f"{w}_fut_idx_short"].astype(float)
        out[w] = ((lo - sh) / (lo + sh)).rolling(WINDOW, min_periods=WINDOW).rank(pct=True)
    return pd.DataFrame(out)


def signals(rk):
    """{rule: +1 / -1 / 0 per day}: known in the evening of that day."""
    side = {w: np.where(rk[w] >= 1 - EDGE, 1, np.where(rk[w] <= EDGE, -1, 0)) for w in rk}
    base = {"fii": side["fii"], "pro": side["pro"], "fiipro": np.where(side["fii"] == side["pro"], side["fii"], 0)}
    base.update({k + "vsclient": np.where(side["client"] == -v, v, 0) for k, v in list(base.items())})
    out = {}
    for k, v in base.items():
        first = np.where(v != np.r_[0, v[:-1]], v, 0)
        out["follow" + k], out["against" + k] = first, -first
    return {k: pd.Series(v, rk.index) for k, v in out.items()}


def main(path, out):
    import book789
    import book789_main_replay_job as J
    import main as bot
    import market_history as mh
    import store_replay as R
    import unwired_rules as U
    days = json.load(gzip.open(path, "rt"))["days"]
    if len(days) < 300:
        sys.exit(f"{len(days)} days stored, 300 needed")
    sig, rows, acc = signals(ranks(days)), 0, {}
    ix = mh.load("idx1d", ["^NSEI", "^NSEBANK"], min(days), None)
    for s, g in ix.groupby("sym"):
        g = g.set_index("ts").sort_index()[["o", "h", "l", "c"]].dropna()
        bars = {k: g[c].to_numpy(float) for k, c in (("Open", "o"), ("High", "h"), ("Low", "l"), ("Close", "c"))}
        no = np.zeros(len(g), bool)
        for name, z in sig.items():
            pre = {"sig": z.reindex(g.index).fillna(0).to_numpy(int), "atr": U.atr14(bars["High"], bars["Low"], bars["Close"]), "eod": no, "xl": no, "xs": no}
            for d, side in (("long", 1), ("short", -1)):
                for k in book789.ATR_KS_EXT:
                    for ex in book789.EXITS_EXT:
                        tag = f"participant_oi__{name}_mr__{d}__1d__atr{book789.kf(float(k))}_exit{ex}_hold{HOLD}_idx__v1"
                        for e, x, gr, _why in J.walk(bot, bars, pre, k, side, HOLD, ex):
                            for b in ("all", "oos" if g.index[e] >= pd.Timestamp("2023-01-01") else "is"):
                                R.add(acc, tag, b, gr - .008, gr, x - e + 1, k * pre["atr"][e - 1] / bars["Open"][e] * 100)
                            rows += 1
    res = R.summary(acc, "1d")
    json.dump({"meta": {"days": len(days), "from": min(days), "to": max(days), "trades": rows, "cost": 0.8}, "rows": res}, open(out, "w"))
    for name in sig:
        p = [r["metrics"]["pfnet"] or 0 for r in res if f"__{name}_mr__" in r["tag"]]
        print(name, "cells", len(p), "median PFnet", round(float(np.median(p)), 3) if p else None, "above 1:", sum(x > 1 for x in p))


if __name__ == "__main__":
    main(*sys.argv[1:3])
