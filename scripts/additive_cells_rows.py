"""Turns the additive cell sums of a research run (scripts/oneil_research.py, oneil_ext_research.py: {"cells": {tag: {gain, loss, n, ..}}}) into the
row format strategy_registry_b2168.py registers. These files keep no split by period and no traded-value split, so those fields stay empty.
Usage: python3 scripts/additive_cells_rows.py OUT.json run1.json [run2.json ...]"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

HOURS = {"1d": 6.25, "1w": 31.25}


def rows(d, known):
    """A tag that an earlier run already registered gets __v2: names are never overwritten."""
    out, none = [], {"n": 0, "pfnet": None}
    for tag, c in d["cells"].items():
        n, tf = c["n"], tag.split("__")[3]
        if not n:
            continue
        tag = tag[:-1] + "2" if tag in known and tag.endswith("__v1") else tag
        held, avg = c["held"] / n, 100 * (c["gain"] - c["loss"]) / n
        out.append({"tag": tag, "metrics": {
            "n": n, "pfnet": round(c["gain"] / c["loss"], 4) if c["loss"] > 0 else None, "pfgross": round(c["gain_g"] / c["loss_g"], 4) if c["loss_g"] > 0 else None,
            "win_pct": round(100 * c["wins"] / n, 1), "avg_net_pct": round(avg, 4), "avg_held_bars": round(held, 2), "avg_held_hours": round(held * HOURS[tf], 2),
            "avg_stop_pct": None, "ret_per_day_pct": round(avg / (max(held, 1) * HOURS[tf] / 6.25), 4), "is": none, "oos": none}})
    return out


def main(out, files):
    import strategy_registry as sr
    known = {s.name for s in sr.REGISTRY if not s.source.startswith("scripts/store_replay.py")}
    raw, stocks = [], 0
    for f in files:
        d = json.load(open(f))
        raw += rows(d, known)
        stocks = max(stocks, d["symbols"])
    json.dump({"meta": {"universe": "full", "stocks_with_data": stocks, "cost": 0.8, "start": "2016-01", "end": "2026-12-21", "oos_from": None}, "raw": raw}, open(out, "w"))
    print(len(raw), "cells")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
