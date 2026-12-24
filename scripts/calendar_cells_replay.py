#!/usr/bin/env python3
"""B-926 / B-931 / B-942 / B-943 / B-944: the unwired pattern-lab cells above PFnet 1 (lunar short 15m / 5m, lunar long 1h, month-effect
long 1h, cup-with-handle long 1h) re-measured on every stored bar instead of Yahoo's 60 / 730 day window. Same rule, stop,
cost and fill code: pattern_lab.r_lunar / r_calendar / r_bases, simulate, and intraday_flatten_rerun.simulate_flat (15:15 exit).
A calendar rule fires on ONE day for the whole market, so trades of one date are one bet: `events`, `events_up` and the PFnet
without the best event date are reported next to the pooled PFnet.

    TF=1h UNI=n200|full python3 scripts/run_on_store.py run calendar_cells_replay.py OUT.json"""
import json
import os
import sys

import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import intraday_flatten_rerun as fl  # noqa: E402
import pattern_lab as pl  # noqa: E402  (reads TF / UNI at import)

RULES = ("month_effect", "lunar_full_new", "base_cup_handle")


def trades_held(sg, o, h, l, c, atr, H, k, cost, side):
    """pattern_lab.simulate one signal at a time, so that every trade keeps its signal bar."""
    out, nxt = [], 0
    for t in np.flatnonzero(sg):
        if t < nxt:
            continue
        one = np.zeros(len(c), bool)
        one[t] = True
        r, held = pl.simulate(one, o, h, l, c, atr, H, k, cost, side)
        if r:
            out.append((int(t), float(r[0]), int(held[0])))
            nxt = t + 1 + held[0]
    return out


def pf(x):
    x = np.asarray(x, float)
    lo = -x[x < 0].sum()
    return round(float(x[x > 0].sum() / lo), 3) if lo > 0 else None


def summary(rows, cost):
    r = np.array([x[1] for x in rows])
    by = {}
    for d, v, _ in rows:
        by.setdefault(d, []).append(v)
    tot = {d: sum(v) for d, v in by.items()}
    best = max(tot, key=tot.get)
    yr = {}
    for d, v, _ in rows:
        yr.setdefault(d[:4], []).append(v)
    return {"n": len(r), "pfnet": pf(r), "pfgross": pf(r + cost), "win_pct": round(100 * float((r > 0).mean()), 1),
            "avg_net_pct": round(100 * float(r.mean()), 3), "avg_held_bars": round(float(np.mean([x[2] for x in rows])), 1),
            "events": len(by), "events_up": sum(1 for v in tot.values() if v > 0),
            "pfnet_ex_best_event": pf([x[1] for x in rows if x[0] != best]), "best_event": best,
            "by_year": {y: {"n": len(v), "pfnet": pf(v)} for y, v in sorted(yr.items())}}


def main(out):
    import main as app
    cost = app.ROUND_TRIP_COST_PCT / 100.0
    syms = sorted(app._load_nse_universe_from_file()) if pl.UNI == "full" else sorted(set(app.SWING_WATCHLIST) - set(app.ETF_SYMBOLS))
    acc, done = {}, 0
    for s in syms:
        try:
            df = pl.clean_bars(app.fetch_ohlc(s, "max", pl.TF).set_index("Date")[["Open", "High", "Low", "Close", "Volume"]].dropna())
        except ValueError:
            continue
        if len(df) < 120:
            continue
        done += 1
        o, h, l, c, v = (df[x].to_numpy(float) for x in ("Open", "High", "Low", "Close", "Volume"))
        atr = pl.atr_arr(h, l, c)
        sigs = {**pl.r_calendar(o, h, l, c, v, idx=df.index), **pl.r_lunar(o, h, l, c, v, idx=df.index)}
        if pl.TF == "1h":
            sigs["base_cup_handle"] = pl.r_bases(o, h, l, c, v)["base_cup_handle"]
        day = np.array(df.index.strftime("%Y-%m-%d"))
        cut, noentry, dci = fl.flatten_masks(df.index, pl.TF) if pl.TF != "1d" else (None, None, None)
        for rule in RULES:
            for dname, sg, side in zip(("long", "short"), sigs.get(rule, ()), (1, -1)):
                sg = np.asarray(sg, bool)
                if not sg.any():
                    continue
                fam, _, var = rule.partition("_")
                for k in pl.KS:
                    ks = "none" if not k else str(k).replace(".", "d")
                    for H in pl.HOLDS:
                        tag = f"{fam}__{var}__{dname}__{pl.TF}__atr{ks}_h{H}__v1"
                        acc.setdefault(tag, []).extend((day[t], r, b) for t, r, b in trades_held(sg, o, h, l, c, atr, H, k, cost, side))
                    tag = fl.flat_tag(f"{fam}__{var}__{dname}__{pl.TF}__atr{ks}_h{pl.PER_DAY}__v1")
                    for t in np.flatnonzero(sg):       # a calendar signal is at most one a fortnight: no overlap inside a day
                        one = np.zeros(len(c), bool)
                        one[t] = True
                        nets, _g, held, _w = fl.simulate_flat(one, o, h, l, c, atr, pl.PER_DAY, k, cost, side, noentry, dci)
                        if nets:
                            acc.setdefault(tag, []).append((day[t], float(nets[0]), int(held[0])))
    res = {t: summary(r, cost) for t, r in sorted(acc.items()) if r}
    json.dump({"tf": pl.TF, "universe": pl.UNI, "symbols": done, "cost_round_trip": cost, "source": "market-data-v1 store",
               "results": res}, open(out, "w"), indent=0)
    for t, m in sorted(res.items(), key=lambda x: -(x[1]["pfnet"] or 0)):
        print(t, m["pfnet"], "gross", m["pfgross"], "n", m["n"], "events", m["events"], "up", m["events_up"], "ex-best", m["pfnet_ex_best_event"], m["by_year"])


if __name__ == "__main__":
    main(sys.argv[1])
