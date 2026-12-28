"""Turns the result file of a research run into the row format strategy_registry_b2168.py registers. Two kinds of file are read:
  additive cell sums   {"cells": {tag: {gain, loss, n, ..}}}                       scripts/oneil_research.py, oneil_ext_research.py
  finished figures     {"results": {tag: {n, pfnet, win_pct, avg_net_pct, ..}}} or {"rows": [{tag, ..}]}
A finished figure may carry its own split ("is" / "oos": {n, pfnet}); otherwise those fields stay empty.
Usage: python3 scripts/additive_cells_rows.py OUT.json run1.json [run2.json ...]"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HOURS = {"1w": 31.25, "1d": 6.25, "4h": 3.125, "1h": 1.0, "15m": 0.25, "5m": 1 / 12}
NONE = {"n": 0, "pfnet": None}


def clean(tag, known):
    if "__x__" in tag:  # entry with a filter from another family: the filter becomes one parameter, the name keeps the usual six parts
        own, flt = tag.split("__x__")
        p, q = own.split("__"), flt.split("__")
        p[4] += "_flt" + "".join(ch for ch in q[0].removeprefix("oneil_") + (q[4] if len(q) > 4 else "") if ch.isalnum())
        tag = "__".join(p)
    base, _, v = tag.rpartition("__v")
    while tag in known:  # names are never overwritten: the next version
        v = int(v) + 1
        tag = f"{base}__v{v}"
    return tag


def rows(d, known):
    r = d.get("cells") or d.get("results") or d["rows"]
    out = []
    for tag, c in r.items() if isinstance(r, dict) else ((x["tag"], x) for x in r):
        n = c["n"]
        if not n:
            continue
        if "gain" in c:
            pf, pg = (round(c[a] / c[b], 4) if c[b] > 0 else None for a, b in (("gain", "loss"), ("gain_g", "loss_g")))
            held, avg, win = c["held"] / n, 100 * (c["gain"] - c["loss"]) / n, round(100 * c["wins"] / n, 1)
        else:
            pf, pg, win = c["pfnet"], c.get("pfgross", c.get("pf_gross")), c["win_pct"]
            held, avg = c.get("avg_held_bars", c.get("avg_hold_bars")) or 0, c.get("avg_net_pct", c.get("expectancy_pct"))
        tag = clean(tag, known)
        h = held * HOURS[tag.split("__")[3]]
        out.append({"tag": tag, "metrics": {"n": n, "pfnet": pf, "pfgross": pg, "win_pct": win, "avg_net_pct": None if avg is None else round(avg, 4), "avg_held_bars": round(held, 2),
                                            "avg_held_hours": round(h, 2), "avg_stop_pct": None, "ret_per_day_pct": None if avg is None else round(avg / max(h / 6.25, 1), 4),
                                            "is": c.get("is") or NONE, "oos": c.get("oos") or NONE}})
    return out


def main(out, files):
    import strategy_registry as sr
    known = {s.name for s in sr.REGISTRY if not s.source.startswith("scripts/store_replay.py")}
    raw, stocks = [], 0
    for f in files:
        d = json.load(open(f))
        raw += rows(d, known)
        stocks = max(stocks, d.get("symbols") or d.get("symbols_fetched") or 0)
    json.dump({"meta": {"universe": "full", "stocks_with_data": stocks, "cost": 0.8, "start": "2016-01", "end": "2026-12-21", "oos_from": None}, "raw": raw}, open(out, "w"))
    print(len(raw), "cells")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
