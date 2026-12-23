"""B-2062 research: further PDH/PDL + first-15m-candle variants from web research, each its own family.
Reuses sim/bars/STOPS/EXITS/WINS from sr_intraday_b2061_20261218.py. usage: sr_intraday_b2062_20261218.py <out.json>"""
import json, sys
from multiprocessing import Pool
import numpy as np, pandas as pd
import sr_intraday_b2061_20261218 as B

FAMS = ("pdhl_sweep", "gap_go", "gap_fade", "orin_brk", "ornr_brk", "orconf_brk")


def signals(fam, d, ent_end, T, O, H, L, C, orh, orl, pdh, pdl, day_open, atr15):
    s = 1 if d == "long" else -1
    broke = False
    orr = orh - orl
    # day-level preconditions
    if fam == "gap_go" and not ((s == 1 and day_open > pdh) or (s == -1 and day_open < pdl)):
        return None
    if fam == "gap_fade" and not ((s == -1 and day_open > pdh) or (s == 1 and day_open < pdl)):
        return None
    if fam == "orin_brk" and not (orh < pdh and orl > pdl):
        return None  # first 15m candle inside yesterday's range
    if fam == "ornr_brk" and not (orr < 1.0 * atr15):
        return None  # first 15m candle no wider than prev day mean 15m bar (narrow for an open)
    if fam == "orconf_brk":
        lv, ol = (pdh, orh) if s == 1 else (pdl, orl)
        if abs(ol / lv - 1) > 0.003:
            return None  # 15m candle extreme within 0.3% of the prev-day level (double level)
    for i in range(len(C)):
        if T[i] < "09:30":
            continue
        if T[i] > ent_end:
            return None
        if fam == "pdhl_sweep":  # failed break: closed beyond the level, then closes back inside -> fade
            lv = pdh if s == -1 else pdl
            if not broke:
                if (s == -1 and C[i] > lv) or (s == 1 and C[i] < lv):
                    broke = True
                continue
            if (s == -1 and C[i] < lv) or (s == 1 and C[i] > lv):
                return i, (H[: i + 1].max() if s == -1 else L[: i + 1].min()), (pdl if s == -1 else pdh)
        elif fam == "gap_go":  # gap beyond the level; first 15m holds; break of 15m extreme
            if (s == 1 and orl <= pdh) or (s == -1 and orh >= pdl):
                return None
            if (s == 1 and C[i] > orh) or (s == -1 and C[i] < orl):
                return i, (orl if s == 1 else orh), None
        elif fam == "gap_fade":  # gapped beyond, closes back inside the prev-day range -> gap fill
            lv = pdh if s == -1 else pdl
            if (s == -1 and C[i] < lv) or (s == 1 and C[i] > lv):
                return i, (H[: i + 1].max() if s == -1 else L[: i + 1].min()), (pdl if s == -1 else pdh)
        else:  # orin / ornr / orconf: break of the 15m candle
            if (s == 1 and C[i] > orh) or (s == -1 and C[i] < orl):
                tg = (pdh if s == 1 else pdl) if fam == "orin_brk" else None
                return i, (orl if s == 1 else orh), tg
    return None


def work(k):
    prev = pd.read_csv(B.FILES[k - 1]); cur = pd.read_csv(B.FILES[k])
    out = {}
    pg = {s: g for s, g in prev.groupby("sym")}
    for sym, g in cur.groupby("sym"):
        if sym not in pg:
            continue
        p = pg[sym]; pdh, pdl = p.h.max(), p.l.min()
        pb15 = B.bars(p, "15m"); atr15 = float((pb15.h - pb15.l).mean())
        for tf in ("5m", "15m"):
            b = B.bars(g, tf); pb = B.bars(p, tf)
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
                    for wn, we in B.WINS:
                        sg = signals(fam, d, we, T, O, H, L, C, orh, orl, pdh, pdl, day_open, atr15)
                        if not sg or sg[0] + 1 >= len(C):
                            continue
                        i, lstop, ltgt = sg; e = C[i]
                        for sk, kk in B.STOPS:
                            stop = lstop if sk == "lvl" else e - s * kk * atr
                            if s * (e - stop) <= 0:
                                continue
                            for ex in B.EXITS:
                                r = B.sim(s, e, stop, H[i + 1:], L[i + 1:], C[i + 1:], atr, ex, ltgt)
                                if r is not None:
                                    out.setdefault((fam, d, tf, wn, sk, kk, ex[0], ex[1]), []).append(r)
    return out


if __name__ == "__main__":
    res = {}
    with Pool(4) as pool:
        for o in pool.imap_unordered(work, range(1, len(B.FILES)), chunksize=2):
            for key, v in o.items():
                res.setdefault(key, []).extend(v)
    days = len(B.FILES) - 1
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
    json.dump({"ref": "B-2062 (2026-12-18) web-research S/R variants", "days": days, "rows": rows},
              open(sys.argv[1], "w"), indent=0)
    print(len(rows), "cells,", sum(r["pfnet"] > 1 for r in rows), "above 1.00")
    for r in rows[:15]:
        print(r["tag"], r["n"], r["pfnet"], r["avg_net_pct"], r["win_pct"])
