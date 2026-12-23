"""B-950: Chan's cross-sectional opening-gap reversion, short side: every day short the tenth of stocks that opened highest against
their last close and cover at the close. PFnet 1.03 to 1.04 in the registry assumes a fill at the very opening price, the same price
that is needed to rank all stocks. Here: (a) the daily version by year and by traded value, (b) the same days on 5-minute bars with
the fill at the open, 09:20, 09:30 and 10:15. Stop 2.5 x ATR14 (daily), exit at the last bar that ends by 15:15, 0.8% cost.
Usage: STORE_BARS=DIR python3 docs/research/xs_o2c_delay_20261223.py OUT.json"""
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import run_on_store as ros  # noqa: E402

COST = .008


def pf(r):
    r = np.asarray(r, float)
    lo = -r[r < 0].sum()
    return round(float(r[r > 0].sum() / lo), 3) if lo > 0 else None


rows = []
for s in json.load(open(os.path.join(ros.BARS, "1d.json"))):
    if not s.endswith(".NS"):
        continue
    d = ros.bars(s, "1d")
    d = d[~d.index.duplicated()]
    if len(d) < 60:
        continue
    pc = d["Close"].shift(1)
    tr = np.fmax(d["High"] - d["Low"], np.fmax((d["High"] - pc).abs(), (d["Low"] - pc).abs()))
    rows.append(pd.DataFrame({"sym": s, "day": d.index, "gap": d["Open"] / pc - 1, "o": d["Open"], "h": d["High"], "c": d["Close"],
                              "atr": tr.rolling(14).mean().shift(1), "tv": (d["Close"] * d["Volume"]).rolling(20).median().shift(1)}))
P = pd.concat(rows, ignore_index=True).dropna()
P = P[(P["gap"].abs() < .25) & (P["h"] / P["o"] < 1.4) & (P["o"] > 0)]
P["rk"] = P.groupby("day")["gap"].rank(pct=True)
T = P[P["rk"] > .9].copy()
stop = T["o"] + 2.5 * T["atr"]
T["net"] = np.where(T["h"] >= stop, -(stop / T["o"] - 1), 1 - T["c"] / T["o"]) - COST
res = {"daily": {"n": len(T), "pfnet": pf(T["net"]), "pfgross": pf(T["net"] + COST), "avg_gap_pct": round(100 * T["gap"].mean(), 2),
                 "by_year": {int(y): [len(v), pf(v)] for y, v in T.groupby(T["day"].dt.year)["net"]},
                 "by_traded_value_cr": {n: [int(m.sum()), pf(T["net"][m])] for n, m in (("under 1", T["tv"] < 1e7), ("1 to 10", (T["tv"] >= 1e7) & (T["tv"] < 1e8)), ("over 10", T["tv"] >= 1e8))}}}
first = pd.Timestamp(np.load(os.path.join(ros.BARS, "5m_ts.npy"), mmap_mode="r").min()).normalize()
late = {t: [] for t in ("09:15 open", "09:20", "09:30", "10:15")}
R = T[T["day"] >= first]
for s, g in R.groupby("sym"):
    m = ros.bars(s, "5m")
    if m is None:
        continue
    by = dict(list(m.groupby(m.index.normalize())))
    for r in g.itertuples():
        b = by.get(r.day)
        if b is None or len(b) < 60:
            continue
        hm = b.index.hour * 60 + b.index.minute
        for t, start in (("09:15 open", 555), ("09:20", 560), ("09:30", 570), ("10:15", 615)):
            w = b[(hm >= start) & (hm <= 910)]
            if not len(w) or w.index[0].hour * 60 + w.index[0].minute > start + 5:
                continue
            e, st = w["Open"].iloc[0], w["Open"].iloc[0] + 2.5 * r.atr
            hit = np.flatnonzero(w["High"].to_numpy() >= st)
            x = max(st, w["Open"].iloc[hit[0]]) if len(hit) else w["Close"].iloc[-1]
            late[t].append((r.tv, 1 - x / e - COST))
res["by_entry_time"] = {t: {"n": len(v), "pfnet": pf([x[1] for x in v]), "pfgross": pf(np.array([x[1] for x in v]) + COST),
                            "pfnet_over_10cr": pf([x[1] for x in v if x[0] >= 1e8])} for t, v in late.items() if v}
res["five_minute_days"] = [str(first.date()), str(R["day"].max().date())]
json.dump(res, open(sys.argv[1], "w"), indent=1)
print(json.dumps(res))
