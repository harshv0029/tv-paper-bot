#!/usr/bin/env python3
"""B-2043 S2: write docs/index_intraday_cells.json (the NIFTY / SENSEX engine's wired cells) from the compact index
category sweep file (scripts/index_category_sweep.py --compact-out, committed as
docs/backtest_data/index_category_sweep_<RUN_ID>.json).

Wiring rule (CLAUDE.md): pooled PFnet > 1.00 (strict, a number: a pooled key with no losing trade has no PFnet and is
left out, fail closed). Symbols nifty / sensex only. One cell per signal (family, variant, symbol, direction, tf): of its
exit-grid cells that clear the pooled rule, the one with the highest return per day (CLAUDE.md: order variants by return
per day), as scripts/gen_mcx_intraday_cells.py does, so one signal is not paper-traded 50 times.
Hold (strategy_registry_index_ip.py avg_held_hrs) = the pooled key's n-weighted average hold across both symbols.

usage: python3 scripts/gen_index_intraday_cells.py <index_category_sweep_<RUN_ID>.json> [--out docs/index_intraday_cells.json]
"""
import argparse
import json
import os

SYMS = {"nifty": "^NSEI", "sensex": "^BSESN"}
KEEP = ("tag", "family", "variant", "sym", "symbol", "dir", "tf", "category", "atr_k", "exit", "pooled_pfnet",
        "pfnet", "n", "win_pct", "ret_per_day_pct", "avg_held_hrs", "view1_viable")


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def pooled_holds(cells: dict) -> dict:
    """pooled_key -> n-weighted average hold (hours) across its per-symbol cells."""
    acc = {}
    for c in cells.values():
        k, n, h = c.get("pooled_key"), int(c.get("n") or 0), _f(c.get("avg_held_hrs"))
        if not k or n <= 0 or h is None:
            continue
        a = acc.setdefault(k, [0.0, 0])
        a[0] += h * n
        a[1] += n
    return {k: round(s / n, 3) for k, (s, n) in acc.items() if n}


def pick(compact: dict) -> list:
    cells = compact.get("cells") or {}
    pooled = compact.get("pooled_gt1") or {}
    holds = pooled_holds(cells)
    best = {}
    for tag, c in cells.items():
        if c.get("sym") not in SYMS or c.get("symbol") != SYMS[c["sym"]]:
            continue
        pf = _f(c.get("pooled_pfnet"))
        if not c.get("pooled_gt1") or pf is None or pf <= 1.0:
            continue
        key = (c["family"], c["variant"], c["sym"], c["dir"], c["tf"])
        rpd = _f(c.get("ret_per_day_pct")) or 0.0
        if key not in best or rpd > best[key][0]:
            best[key] = (rpd, dict(c, tag=tag))
    rows = []
    for _rpd, c in best.values():
        r = {k: c.get(k) for k in KEEP}
        g = pooled.get(c.get("pooled_key")) or {}
        r.update(pooled_tag=c.get("pooled_key"), pooled_n=int(g.get("n") or 0),
                 sum_win_pct=g.get("sum_win"), sum_loss_pct=g.get("sum_loss"),
                 pooled_avg_held_hrs=holds.get(c.get("pooled_key")))
        rows.append(r)
    rows.sort(key=lambda r: (-(_f(r.get("ret_per_day_pct")) or 0.0), r["tag"]))
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("results")
    ap.add_argument("--out", default=os.path.join("docs", "index_intraday_cells.json"))
    a = ap.parse_args(argv)
    with open(a.results) as f:
        compact = json.load(f)
    rows = pick(compact)
    with open(a.out, "w") as f:
        json.dump({"source": os.path.basename(a.results),
                   "rule": "pooled PFnet > 1.00 (strict); nifty/sensex; best ret/day per signal; same-day exit",
                   "cells": rows}, f, indent=1)
        f.write("\n")
    print(f"wired {len(rows)} NIFTY/SENSEX cells -> {a.out}")
    return rows


if __name__ == "__main__":
    main()
