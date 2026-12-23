"""B-2061 research: support/resistance at prev-day high/low (PDH/PDL) and the first 15m candle high/low (OR15).
5m archive docs/intraday/5m, 0.8% round-trip cost, entry at the signal bar close, ATR = previous day's mean bar range
(same timeframe, no lookahead), exits B-1907 set + level target. usage: sr_intraday_b2061_20261218.py <out.json>"""
import json, glob, sys
from multiprocessing import Pool
import numpy as np, pandas as pd
R = "/home/user/tv-paper-bot"; COST = 0.8
FILES = sorted(glob.glob(f"{R}/docs/intraday/5m/*.csv.gz"))
STOPS = [("lvl", None), ("atr", 0.5), ("atr", 1.0), ("atr", 1.5), ("atr", 2.5), ("atr", 4.0)]
EXITS = [("close", None), ("r", 1), ("r", 1.5), ("r", 2), ("r", 3), ("be", 0.5), ("be", 1), ("trailatr", None),
         ("trailpct", 2), ("trailpct", 5), ("lvltgt", None)]
FAMS = ("orb15_brk", "orb15_pdclear", "pdhl_brk", "pdhl_rej", "pdhl_retest")
WINS = (("w1030", "10:30"), ("w1430", "14:30"))


def sim(s, e, stop, H, L, C, atr, ex, lvl_tgt):
    risk = abs(e - stop)
    if risk <= 0:
        return None
    kind, p = ex
    tgt = e + s * p * risk if kind == "r" else (lvl_tgt if kind == "lvltgt" and lvl_tgt and s * (lvl_tgt - e) > 0 else None)
    st = stop; best = e; armed = False
    for h, l, c in zip(H, L, C):
        if (s == 1 and l <= st) or (s == -1 and h >= st):
            return s * (st / e - 1) * 100 - COST
        if tgt is not None and ((s == 1 and h >= tgt) or (s == -1 and l <= tgt)):
            return s * (tgt / e - 1) * 100 - COST
        best = max(best, c) if s == 1 else min(best, c)
        if kind == "be" and s * (c - e) >= p * risk and s * (e - st) > 0:
            st = e
        elif kind == "trailatr":
            if s * (best - e) >= risk:
                armed = True
            if armed:
                st = max(st, best - atr) if s == 1 else min(st, best + atr)
        elif kind == "trailpct":
            st = max(st, best * (1 - p / 100)) if s == 1 else min(st, best * (1 + p / 100))
    return s * (C[-1] / e - 1) * 100 - COST


def bars(df, tf):
    df = df.sort_values("ts")
    df = df.assign(t=df.ts.str[11:16])
    if tf == "15m":
        df = df.assign(k=np.arange(len(df)) // 3).groupby("k").agg(
            t=("t", "first"), o=("o", "first"), h=("h", "max"), l=("l", "min"), c=("c", "last"))
    return df


def signals(fam, d, ent_end, T, O, H, L, C, orh, orl, pdh, pdl, day_open):
    """Returns (i, side, level_stop, level_target) for the first signal of this family/side, or None."""
    s = 1 if d == "long" else -1
    above = None
    for i in range(len(C)):
        if T[i] < "09:30":
            continue
        if T[i] > ent_end:
            return None
        if fam == "orb15_brk":
            if (s == 1 and C[i] > orh) or (s == -1 and C[i] < orl):
                return i, (orl if s == 1 else orh), (pdh if s == 1 else pdl)
        elif fam == "orb15_pdclear":
            if (s == 1 and C[i] > max(orh, pdh)) or (s == -1 and C[i] < min(orl, pdl)):
                return i, (orl if s == 1 else orh), None
        elif fam == "pdhl_brk":
            if (s == 1 and day_open > pdh) or (s == -1 and day_open < pdl):
                return None  # gapped through the level: no break to trade
            if (s == 1 and C[i] > pdh) or (s == -1 and C[i] < pdl):
                return i, (L[i] if s == 1 else H[i]), None
        elif fam == "pdhl_rej":  # long = bounce off PDL support, short = rejection at PDH resistance
            if (s == 1 and day_open < pdl) or (s == -1 and day_open > pdh):
                return None
            if s == 1 and L[i] <= pdl and C[i] > pdl:
                return i, L[i], orh
            if s == -1 and H[i] >= pdh and C[i] < pdh:
                return i, H[i], orl
        elif fam == "pdhl_retest":  # broken resistance turns support (and mirror)
            lv = pdh if s == 1 else pdl
            if above is None:
                if (s == 1 and C[i] > lv) or (s == -1 and C[i] < lv):
                    above = i
                continue
            if (s == 1 and L[i] <= lv * 1.001 and C[i] > lv) or (s == -1 and H[i] >= lv * 0.999 and C[i] < lv):
                return i, (L[i] if s == 1 else H[i]), None
    return None


def work(k):
    prev = pd.read_csv(FILES[k - 1]); cur = pd.read_csv(FILES[k])
    out = {}
    pg = {s: g for s, g in prev.groupby("sym")}
    for sym, g in cur.groupby("sym"):
        if sym not in pg:
            continue
        p = pg[sym]; pdh, pdl = p.h.max(), p.l.min()
        for tf in ("5m", "15m"):
            b = bars(g, tf); pb = bars(p, tf)
            atr = float((pb.h - pb.l).mean())
            orb = b[b.t < "09:30"]
            if orb.empty or atr <= 0:
                continue
            orh, orl, day_open = orb.h.max(), orb.l.min(), float(b.o.iloc[0])
            b = b[b.t <= "15:10"]
            T, O, H, L, C = b.t.values, b.o.values, b.h.values, b.l.values, b.c.values
            for fam in FAMS:
                for d in ("long", "short"):
                    s = 1 if d == "long" else -1
                    for wn, we in WINS:
                        sg = signals(fam, d, we, T, O, H, L, C, orh, orl, pdh, pdl, day_open)
                        if not sg or sg[0] + 1 >= len(C):
                            continue
                        i, lstop, ltgt = sg; e = C[i]
                        for sk, kk in STOPS:
                            stop = lstop if sk == "lvl" else e - s * kk * atr
                            if s * (e - stop) <= 0:
                                continue
                            for ex in EXITS:
                                r = sim(s, e, stop, H[i + 1:], L[i + 1:], C[i + 1:], atr, ex, ltgt)
                                if r is not None:
                                    out.setdefault((fam, d, tf, wn, sk, kk, ex[0], ex[1]), []).append(r)
    return out


if __name__ == "__main__":
    res = {}
    with Pool(4) as pool:
        for o in pool.imap_unordered(work, range(1, len(FILES)), chunksize=2):
            for key, v in o.items():
                res.setdefault(key, []).extend(v)
    days = len(FILES) - 1
    rows = []
    for (fam, d, tf, wn, sk, kk, ek, ep), v in res.items():
        v = np.array(v); w = v[v > 0].sum(); l = -v[v < 0].sum()
        ks = "lvl" if sk == "lvl" else f"atr{str(kk).replace('.', 'd')}"
        es = ek if ep is None else f"{ek}{str(ep).replace('.', 'd')}"
        fa, va = fam.split("_", 1)
        rows.append({"tag": f"sr_{fa}__{va}__{d}__{tf}__{wn}_{ks}_{es}__v1", "dir": d, "tf": tf, "n": len(v),
                     "pfnet": round(w / l, 3) if l else 99.0, "avg_net_pct": round(v.mean(), 3),
                     "win_pct": round((v > 0).mean() * 100, 1), "sum_net_pct_per_day": round(v.sum() / days, 2),
                     "stop": ks, "exit": es, "window": wn})
    rows.sort(key=lambda r: -r["pfnet"])
    json.dump({"ref": "B-2061 (2026-12-18) PDH/PDL + first-15m-candle levels", "days": days, "rows": rows},
              open(sys.argv[1], "w"), indent=0)
    print(len(rows), "cells,", sum(r["pfnet"] > 1 for r in rows), "above 1.00")
    for r in rows[:15]:
        print(r["tag"], r["n"], r["pfnet"], r["avg_net_pct"], r["win_pct"])
