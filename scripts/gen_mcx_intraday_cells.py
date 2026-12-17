#!/usr/bin/env python3
"""B-2023: write docs/mcx_intraday_cells.json (the MCX PAPER engine's wired cells) from an MCX category sweep result.

Wiring rule (CLAUDE.md): pooled PFnet > 1.00 (strict) is the only condition. One paper cell per signal
(family, variant, symbol, direction, tf): of its exit-grid cells that clear the pooled rule, the one with the highest
return per day (CLAUDE.md: order variants by return per day), so the same signal is not paper-traded 50 times.
Cells already live as MCX daily option cells (docs/mcx_live_cells.json) are not touched.

usage: python3 scripts/gen_mcx_intraday_cells.py <sweep_results.json> [--out docs/mcx_intraday_cells.json]
"""
import argparse
import json
import os

KEEP = ("tag", "family", "variant", "sym", "symbol", "dir", "tf", "category", "atr_k", "exit", "pooled_pfnet",
        "pfnet", "n", "win_pct", "ret_per_day_pct", "avg_held_hrs", "view1_viable")


def pick(cells: dict) -> list:
    best = {}
    for tag, c in cells.items():
        try:
            if not c.get("pooled_gt1") or c.get("pooled_pfnet") is None or float(c["pooled_pfnet"]) <= 1.0:
                continue
        except (TypeError, ValueError):
            continue
        key = (c["family"], c["variant"], c["sym"], c["dir"], c["tf"])
        rpd = float(c.get("ret_per_day_pct") or 0.0)
        if key not in best or rpd > best[key][0]:
            best[key] = (rpd, dict(c, tag=tag))
    rows = [{k: v[1].get(k) for k in KEEP} for v in best.values()]
    rows.sort(key=lambda r: -float(r.get("ret_per_day_pct") or 0.0))
    return rows


_SYMS = {"gc": "GC=F", "si": "SI=F", "cl": "CL=F", "ng": "NG=F"}
_MODES = ("base", "t1R", "t1d5R", "t2R", "t3R", "be0d5R", "be1R", "trailatr", "trail2p", "trail5p")


def pick_from_log(lines) -> list:
    """B-2023 (artifact host blocked): build cells from the sweep job log's `POOLED_PASS {json}` lines. One signal =
    (family, variant, dir, tf); its exit = the passing exit cell with the highest pooled PFnet (ret/day needs the
    per-symbol artifact). Each signal is wired on every symbol of its pool (the pooled rule is the wiring condition)."""
    import re
    best = {}
    for ln in lines:
        i = ln.find("POOLED_PASS {")
        if i < 0:
            continue
        try:
            g = json.loads(ln[i + len("POOLED_PASS "):].strip())
        except Exception:
            continue
        try:  # pooled PFnet from the raw sums (the printed pfnet is rounded, and None when no trade lost)
            sw, sl = float(g["sum_win"]), float(g["sum_loss"])
            g["pfnet"] = round(sw / sl, 4) if sl > 0 else (999.0 if sw > 0 else 0.0)
        except Exception:
            continue
        if not g.get("gt1") or g["pfnet"] <= 1.0:
            continue
        parts = g["tag"].split("__")
        if len(parts) != 6 or not parts[1].endswith("_pool"):
            continue
        m = re.fullmatch(r"atr(\d+)d(\d+)_(.+)", parts[4])
        mode = next((x for x in _MODES if x.lower() == (m.group(3) if m else "")), None)
        if not m or mode is None:
            continue
        key = (g["family"], parts[1][:-5], g["dir"], g["tf"])
        if key not in best or float(g["pfnet"]) > float(best[key]["pfnet"]):
            best[key] = dict(g, variant=parts[1][:-5], atr_k=float(f"{m.group(1)}.{m.group(2)}"), exit=mode)
    rows = []
    for (fam, var, d, tf), g in best.items():
        for sym in g.get("syms") or []:
            if sym not in _SYMS:
                continue
            rows.append({"tag": g["tag"].replace("_pool__", f"_{sym}__", 1), "family": fam, "variant": var, "sym": sym,
                         "symbol": _SYMS[sym], "dir": d, "tf": tf, "category": g.get("category"),
                         "atr_k": g["atr_k"], "exit": g["exit"], "pooled_pfnet": float(g["pfnet"]),
                         "pooled_n": int(g.get("n") or 0), "pooled_tag": g["tag"],
                         "sum_win_pct": round(float(g["sum_win"]), 4), "sum_loss_pct": round(float(g["sum_loss"]), 4)})
    rows.sort(key=lambda r: (-r["pooled_pfnet"], r["tag"]))
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("results")
    ap.add_argument("--from-log", action="store_true", help="results is the sweep job log (POOLED_PASS lines)")
    ap.add_argument("--out", default=os.path.join("docs", "mcx_intraday_cells.json"))
    a = ap.parse_args(argv)
    with open(a.results) as f:
        rows = pick_from_log(f) if a.from_log else pick(json.load(f).get("cells") or {})
    with open(a.out, "w") as f:
        json.dump({"source": os.path.basename(a.results), "rule": "pooled PFnet > 1.00; best ret/day per signal",
                   "cells": rows}, f, indent=1)
        f.write("\n")
    print(f"wired {len(rows)} MCX paper cells -> {a.out}")
    return rows


if __name__ == "__main__":
    main()
