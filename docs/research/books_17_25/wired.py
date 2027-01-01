"""B-2360: replay of the View 7 book cells with the shipped exit, stop, base and hedge functions of fno_book_paper.py over the price paths
that ob.py made (exchange settlement 2021-2026). One position at a time per index, averaged over 5 start days. Usage: wired.py <dir of pkl> <out.json>"""
import datetime as dt
import json
import pickle
import sys

import numpy as np

sys.path.insert(0, ".")
import fno_book_paper as B  # noqa: E402

D, OUT = sys.argv[1], sys.argv[2]
NM = {"putladder": "putladder", "put1x2": "put1x2", "revironfly": "ironfly1", "strangle05": "strangle0.5", "straddle": "straddle", "collar": "collar", "covcall": "covcall"}
CR = {"revironfly", "strangle05", "straddle"}  # stored from the buyer's side


def pf(x):
    lo = -x[x < 0].sum()
    return float(x[x > 0].sum() / lo) if lo > 0 else float("nan")


def trade(v, path, spots, prem, em, cost, m):
    """One trade through the module's own functions; shares of the index."""
    legs, k = [], 1.0
    meta = {"spot": k, "straddle": em, "sessions": m, "base": max(abs(prem), .35 * em)}
    for q in range(1, m + 1):
        fut = 0.0
        for lg in legs:
            if not lg.get("out"):
                lg["last"] = spots[q] - lg["ref"]
            fut += lg["side"] * lg["last"]
        pnl = float(path[q]) + fut
        if q == m:
            break
        if B.daily_exit(v, meta, pnl, q):
            break
        if v["hedge"]:
            B.hedge(v, meta, legs, "X", spots[q])
    return pnl - cost - B.FUT_COST * sum(lg["ref"] for lg in legs), q, len(legs)


NM.update({"put05": "shortput.5", "put1": "shortput1", "jade": "jade", "covcallitm": "covcall_itm", "callspreadput": "bullcall_np", "callratioput": "call_ladder_np", "futput": "fut_put", "riskrev": "riskrev_up"})
B.fut_leg = lambda u, side, s: {"option_type": "FUT", "side": side, "ref": s, "last": 0.0}  # unrounded: prices here are shares of the index
V, rows = {v["kind"]: v for v in B.variants()}, []
G = {u: pickle.load(open(f"{D}/{u}.pkl", "rb")) for u in B.UNDERLYINGS}
for kind, v in V.items():
    if v["shape"] not in NM or NM[v["shape"]] not in {n for n, _r, _p in G["NIFTY"]["out"]}:
        continue  # a cell of books 13 to 16
    got = []
    for u, g in G.items():
        R, P = next((r, p) for n, r, p in g["out"] if n == NM[v["shape"]])
        i, sg = R.i.values, -1 if v["shape"] in CR else 1
        on = {None: np.ones(len(i), bool), "ivmad": g["ivs"][i] > g["mad"][i], "up": g["up"][i], "pop5": g["XF"]["pop5"][i], "dip5": g["XF"]["dip5"][i]}[v["filter"]]
        a = np.flatnonzero((R.t.values == v["dte"]) & on)
        a, done = a[np.argsort(i[a])], {}
        for ph in range(5):
            free = ph
            for z in a:
                if i[z] < free:
                    continue
                if z not in done:
                    m = int(min(R.m.values[z], P.shape[1] - 1))
                    sp = g["spot"][i[z]:i[z] + m + 1] / g["spot"][i[z]]
                    done[z] = trade(v, P[z] * sg, sp, R.prem.values[z], R.em.values[z], R.cost.values[z], m)
                got.append((u, g["days"][i[z]], *done[z]))
                free = i[z] + done[z][1]
    x, d, y = np.array([r[2] for r in got]), np.array([r[3] for r in got]), np.array([r[1][:4] for r in got]).astype(int)
    rows.append({"tag": v["tag"], "kind": kind, "family": "book_opt", "pfnet": round(pf(x), 4), "pf_2123": round(pf(x[y < 2024]), 4), "pf_2426": round(pf(x[y >= 2024]), 4),
                 "n": round(len(x) / 5), "n_2426": round((y >= 2024).sum() / 5), "win_pct": round(100 * float((x > 0).mean()), 2), "avg_index_pct": round(100 * float(x.mean()), 4),
                 "avg_net_pct": round(100 * float(x.mean()) / v["margin_pct"], 4), "worst_index_pct": round(100 * float(x.min()), 2), "avg_hold_days": round(float(d.mean()), 2),
                 "futures_per_trade": round(float(np.mean([r[4] for r in got])), 2),
                 "by_index": {u: round(pf(np.array([r[2] for r in got if r[0] == u])), 2) for u in G},
                 "by_year": {int(k): round(pf(x[y == k]), 2) for k in np.unique(y)}})
    r = rows[-1]
    print(f"{kind:14s} PF {r['pfnet']:.2f} n {r['n']} 21-23 {r['pf_2123']:.2f} 24-26 {r['pf_2426']:.2f} win {r['win_pct']:.0f} avg {r['avg_index_pct']:.2f} worst {r['worst_index_pct']} hold {r['avg_hold_days']} fut {r['futures_per_trade']}", r["by_index"], r["by_year"], flush=True)
json.dump(rows, open(OUT, "w"), indent=1)
