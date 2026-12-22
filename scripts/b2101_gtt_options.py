"""B-2101 (user 2026-12-22 "fixed buy trigger, stop and target ... Try that"): GTT-style bought index options (View 6 idea).

A Kotak GTT is placed by hand and cannot trail, so EVERYTHING is fixed when the order is written: buy trigger, stop, target.
Same-day exit (B-2045). Research only: no orders, nothing wired by this script. Two independent tests:

  proxy <tf>  (5m | 1h) order written at a :20 mark of the hourly run (10:20, 11:20, 12:20; 1h bars: 10:15, 11:15, 12:15) on
              the ATM / 1-strike-OTM weekly CE and PE. Trigger = premium then x (1 + b): b > 0 buy on strength, b < 0 buy a
              dip, b = 0 the no-trigger control. Premium = Black-Scholes PROXY, IV = prior-day India VIX (no smile, no IV moves).
  eod         REAL NSE daily option prices, NIFTY + BANKNIFTY, 2021-2026 (store fno_nse). Order written the evening before
              on the strike nearest the index close; trigger = that evening's option close x (1 + b). A daily bar does not say
              whether the stop or the target came first, so each cell has a pessimistic PF (stop first, and a low before the
              entry counts as a stop) and an optimistic PF (target first). The truth lies between the two.

Costs: 0.5% half spread each side on the premium + the house 0.8% round trip. In a bar that hits stop and target the stop wins;
on the entry bar the target never counts and the stop counts when the bar's low reaches it (pessimistic).
B-1907: stops 10-40% of premium, targets 1/1.5/2/3R and none. Breakeven / trailing exits cannot be placed as a GTT: not swept.
Usage: OUT=<dir> python3 scripts/b2101_gtt_options.py proxy 5m | proxy 1h | proxy 1h pre | eod   -> <dir>/b2101_<mode>.json (full
grid, up to 8 MB: keep it out of git). `pre` = only the days before the 5m window, so the two proxy samples share no day.
The committed summary docs/backtest_data/b2101_gtt_options_20261222.json holds the cells that pass in both samples.
"""
import datetime as dt
import itertools
import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

FIRST_5M = dt.date(2026, 9, 21)
HALF, COST, GAP_MAX = 0.005, 0.008, 0.05
TRIGS = (0.0, 0.05, 0.10, 0.20, 0.30, -0.05, -0.10, -0.20)
STOPS = (0.10, 0.15, 0.20, 0.30, 0.40)
TGTS = (1.0, 1.5, 2.0, 3.0, None)
SIDES = ("both", "ce", "pe", "trend", "counter")


def pf(x):
    x = np.asarray(x, float)
    loss = -x[x < 0].sum()
    return float(x[x > 0].sum() / loss) if loss > 0 else (float("inf") if len(x) else 0.0)


def net(fill, out):
    return (out * (1 - HALF)) / (fill * (1 + HALF)) - 1.0 - COST


def walk(o, h, l, c, b, s, r):
    """Premium bars after the order is written -> (net return, exit bar, reason) or None when never triggered."""
    ref, n = o[0], len(o)
    trig = ref * (1 + b)
    fill = None
    for i in range(n):
        if fill is None:
            if b == 0:
                fill = ref
            elif b > 0 and h[i] >= trig:
                fill = max(o[i], trig)
                if fill > trig * (1 + GAP_MAX):  # the GTT's limit price sits 5% above the trigger
                    return None
            elif b < 0 and l[i] <= trig:
                fill = min(o[i], trig)
            else:
                continue
            stop, tgt = fill * (1 - s), (fill * (1 + s * r) if r else None)
            if l[i] <= stop:
                return net(fill, stop), i, "sl"
            continue
        if l[i] <= stop:
            return net(fill, min(o[i], stop)), i, "sl"
        if tgt and h[i] >= tgt:
            return net(fill, max(o[i], tgt)), i, "tgt"
    return None if fill is None else (net(fill, c[-1]), n - 1, "eod")


def tag(b, s, r, side, extra, tf):
    code = "now" if b == 0 else f"{'brk' if b > 0 else 'dip'}{abs(int(round(b * 100)))}"
    return f"gtt_opt__{extra}_{code}_{side}__long_opt__{tf}__sl{int(s * 100)}_{'r' + str(r).replace('.', 'd') if r else 'close'}__v1"


def want(side, right, up):
    return {"both": True, "ce": right == "call", "pe": right == "put", "trend": (right == "call") == up,
            "counter": (right == "call") != up}[side]


def pick(rows):
    ds = sorted({r[0] for r in rows})
    return ds[int(len(ds) * 0.7)] if ds else None


def cell(recs, oos):
    x = np.array([r[1] for r in recs])
    y = np.array([r[1] for r in recs if r[0] >= oos])
    top = np.sort(x)[:-2] if len(x) > 2 else x
    return {"n": len(x), "pfnet": round(pf(x), 3), "pfnet_oos": round(pf(y), 3), "n_oos": len(y), "pf_ex_top2": round(pf(top), 3),
            "avg_net_pct": round(float(x.mean()) * 100, 2), "win_pct": round(float((x > 0).mean()) * 100, 1)}


def proxy(tf, pre=False):
    import b2022_idxgap_options as G
    import b2075_iv_families as B
    step_min = {"5m": 5, "1h": 60}[tf]
    marks = [dt.time(h, 20 if tf == "5m" else 15) for h in (10, 11, 12)]
    legs = []
    for name in ("NIFTY", "SENSEX"):
        full = G.load(tf, G.FILES[name])
        for day, idx in B.by_day(full).items():
            rows = [full[i] for i in idx]
            v = B.vix_prev(day) if B.in_window(tf, day) and not (pre and day >= FIRST_5M) else None
            if v is None or rows[0][0].time() != dt.time(9, 15):
                continue
            iv, day_open = v[0] / 100.0, rows[0][1]
            for mk in marks:
                bars = [r for r in rows if r[0].time() >= mk and (r[0] + dt.timedelta(minutes=step_min)).time() <= dt.time(15, 15)]
                if len(bars) < 2 or bars[0][0].time() != mk:
                    continue
                spot, up = bars[0][1], bars[0][1] >= day_open
                left = [G.dte(name, r[0]) for r in bars] + [G.dte(name, bars[-1][0] + dt.timedelta(minutes=step_min))]
                exp0 = left[0] <= 365.0 / 252.0  # expires today
                atm, st = round(spot / G.STEP[name]) * G.STEP[name], G.STEP[name]
                for right, otm in itertools.product(("call", "put"), (0, 1)):
                    k = atm + (otm * st if right == "call" else -otm * st)
                    P = lambda s_, t: B.opt_px(name, s_, k, t, iv, right)  # noqa: E731
                    hi, lo = (2, 3) if right == "call" else (3, 2)
                    legs.append((day, f"{mk:%H%M}", otm, right, up, exp0, v[0] < 15.0,
                                 [P(r[1], left[i]) for i, r in enumerate(bars)], [P(r[hi], left[i]) for i, r in enumerate(bars)],
                                 [P(r[lo], left[i + 1]) for i, r in enumerate(bars)], [P(r[4], left[i + 1]) for i, r in enumerate(bars)]))
    oos, out = pick(legs), []
    for b, s, r in itertools.product(TRIGS, STOPS, TGTS):
        hits = []
        for L in legs:
            w = walk(L[7], L[8], L[9], L[10], b, s, r)
            if w:
                hits.append((L[0], w[0], L[1], L[2], L[3], L[4], L[5], L[6]))
        for mk, otm, side, noexp, lowvix in itertools.product([f"{m:%H%M}" for m in marks] + ["all"], (0, 1), SIDES, (0, 1), (0, 1)):
            rec = [x for x in hits if (mk == "all" or x[2] == mk) and x[3] == otm and want(side, x[4], x[5])
                   and not (noexp and x[6]) and not (lowvix and not x[7])]
            if len(rec) >= 20:
                ex = f"t{mk}_{'otm1' if otm else 'atm'}{'_noexp' if noexp else ''}{'_vixlt15' if lowvix else ''}"
                out.append(dict(tag=tag(b, s, r, side, ex, tf), b=b, s=s, r=r, side=side, mark=mk, otm=otm, noexp=noexp,
                                lowvix=lowvix, **cell(rec, oos)))
    return out, {"legs": len(legs), "days": len({x[0] for x in legs}), "oos_from": str(oos)}


def eod():
    import market_history as mh
    import pandas as pd
    step = {"NIFTY": 50, "BANKNIFTY": 100}
    d = mh.load("fno_nse", list(step))
    d = d[d["cp"].isin(["CE", "PE"]) & (d["exp"] >= d["date"])]
    legs = []
    for sym, g in d.groupby("sym"):
        dates = sorted(g["date"].unique())
        fut = {}
        byd = {k: v for k, v in g.groupby("date")}
        for p, q in zip(dates, dates[1:]):
            a, z = byd[p], byd[q]
            und = a["und"].dropna()
            und = float(und.iloc[0]) if len(und) and und.iloc[0] > 0 else None
            exps = sorted(e for e in a["exp"].unique() if e > q)  # still alive after the trading day: never expiry day
            if not exps:
                continue
            near = a[a["exp"] == exps[0]]
            if und is None:  # older files carry no index price: put-call parity strike (smallest |C - P|)
                pv = near.pivot_table(index="strike", columns="cp", values="c")
                if "CE" not in pv or "PE" not in pv or not len(pv.dropna()):
                    continue
                pv = pv.dropna()
                k0 = float((pv["CE"] - pv["PE"]).abs().idxmin())
                und = k0 + float(pv.loc[k0, "CE"] - pv.loc[k0, "PE"])
            up = und >= fut.get("last", und)
            fut["last"] = und
            if (pd.Timestamp(exps[0]) - pd.Timestamp(q)).days > 10:
                continue
            atm = round(und / step[sym]) * step[sym]
            nz = z[z["exp"] == exps[0]].set_index(["strike", "cp"])
            na = near.set_index(["strike", "cp"])
            for cp, otm in itertools.product(("CE", "PE"), (0, 1, 3)):
                k = float(atm + (otm if cp == "CE" else -otm) * step[sym])
                if (k, cp) not in nz.index or (k, cp) not in na.index:
                    continue
                y, x = na.loc[(k, cp)], nz.loc[(k, cp)]
                if min(y["vol"], x["vol"]) < 100 or min(y["c"], x["o"], x["l"]) <= 0:
                    continue
                legs.append((pd.Timestamp(q).date(), otm, "call" if cp == "CE" else "put", up, float(y["c"]), float(x["o"]),
                             float(x["h"]), float(x["l"]), float(x["c"]), sym))
    oos, out = pick(legs), []
    for b, s, r in itertools.product(TRIGS, STOPS, TGTS):
        hits = []
        for q, otm, right, up, ref, o, h, l, c, sym in legs:
            trig = ref * (1 + b)
            if b == 0:
                fill, atopen = o, True
            elif b > 0:
                if h < trig:
                    continue
                fill, atopen = max(o, trig), o >= trig
                if fill > trig * (1 + GAP_MAX):
                    continue
            else:
                if l > trig:
                    continue
                fill, atopen = min(o, trig), o <= trig
            stop, tgt = fill * (1 - s), (fill * (1 + s * r) if r else None)
            sl, tp = l <= stop, bool(tgt) and h >= tgt
            pess = stop if sl else tgt if tp and (atopen or b > 0) else c
            # a buy on strength saw every later high after the fill; a dip buy saw every later low after it
            opti = tgt if tp else stop if sl and (atopen or b < 0 or c <= stop) else c
            hits.append((q, net(fill, pess), net(fill, opti), otm, right, up, sym))
        for otm, side, sy in itertools.product((0, 1, 3), SIDES, ("all",) + tuple(step)):
            rec = [x for x in hits if x[3] == otm and want(side, x[4], x[5]) and sy in ("all", x[6])]
            if len(rec) >= 30:
                row = dict(tag=tag(b, s, r, side, f"eve_otm{otm}_{sy.lower()}", "1d"), b=b, s=s, r=r, side=side, otm=otm, sym=sy,
                           **cell(rec, oos))
                row["pf_optimistic"] = round(pf([x[2] for x in rec]), 3)
                out.append(row)
    return out, {"legs": len(legs), "days": len({x[0] for x in legs}), "first": str(min(x[0] for x in legs)), "oos_from": str(oos)}


def main():
    mode = sys.argv[1]
    rows, meta = proxy(sys.argv[2], "pre" in sys.argv) if mode == "proxy" else eod()
    name = "_".join(sys.argv[1:]) if mode == "proxy" else "eod"
    rows.sort(key=lambda x: -x["pfnet"])
    with open(os.path.join(os.environ.get("OUT", "."), f"b2101_{name}.json"), "w") as f:
        json.dump({"meta": meta, "cells": len(rows), "over_1": sum(x["pfnet"] > 1 for x in rows), "rows": rows}, f, separators=(",", ":"))
    good = [x for x in rows if x["pfnet"] > 1 and x["pfnet_oos"] > 1 and x["n"] >= 30]
    print(name, meta, "cells", len(rows), "PF>1", sum(x["pfnet"] > 1 for x in rows), "also OOS>1, n>=30:", len(good))
    for b in TRIGS:
        z = [x for x in rows if x["b"] == b]
        if z:
            print(f"  b={b:+.2f} cells {len(z)} median PF {np.median([x['pfnet'] for x in z]):.3f} >1 {np.mean([x['pfnet'] > 1 for x in z]):.0%}",
                  f"median optimistic {np.median([x['pf_optimistic'] for x in z]):.3f}" if "pf_optimistic" in z[0] else "")
    for x in good[:12]:
        print("  ", {k: v for k, v in x.items() if k not in ("b", "s", "r", "side", "mark", "otm", "noexp", "lowvix", "sym")})


if __name__ == "__main__":
    main()
