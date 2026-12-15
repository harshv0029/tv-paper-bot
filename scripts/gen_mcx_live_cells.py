"""Writes docs/mcx_live_cells.json: every exact-rule (no ATR stop) 1d MCX sweep cell with PFnet > 1 (B-2023: the one wiring condition), not failed by its replay, on a
symbol that has a verified Kotak MCX mini mapping (GC/SI/CL/NG). main._MCX_DAILY_CELLS trades this list."""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from strategy_registry import PFNET_LIVE_FLOOR  # 2026-10-21 user: wiring = PFnet >= 1, never the old 1.1
D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs")
SYM = {"gc": "GC=F", "si": "SI=F", "cl": "CL=F", "ng": "NG=F"}
PARAMS = {"sma_crossover": {"fast": 9, "slow": 21}, "rsi_reversal": {"rsi_period": 14, "oversold": 30, "overbought": 70}}
r = json.load(open(os.path.join(D, "mcx_sweep_results.json")))
r = r.get("results", r)
# B-1270: a cell whose main-calling replay (docs/backtest_data/mcx_live_replay_run_*.json) is below PFnet 1.0 is not wired (one condition: replay PFnet >= 1).
import glob
REPLAY = {}
for fn in sorted(glob.glob(os.path.join(D, "backtest_data", "mcx_live_replay_run_*.json"))):
    for rr in json.load(open(fn)).get("rows", []):
        REPLAY[rr["tag"]] = rr["pfnet"]
cells = []
for tag, m in r.items():
    p = tag.split("__")
    if not isinstance(m, dict) or p[3] != "1d" or p[4] != "atrnone" or p[1] not in SYM or not (m.get("pfnet") or 0) > 1:
        continue
    if tag in REPLAY and REPLAY[tag] < 1.0:
        continue
    # B-2023 (user 2026-12-15 "wire every variant with PFnet > 1.00"): pooled PFnet > 1 is the one wiring condition (plus replay >= 1 above).
    # The old extra filter (both ATR-stopped siblings must also clear) is dropped. ATR-stopped tags are NOT wired as their own cells: the live
    # path exits on the signal flag + the option leg's own SL and never runs the underlying ATR stop, so an ATR-only pass would trade as atrnone.
    cells.append([tag, SYM[p[1]], p[0], PARAMS.get(p[0], {}), round(float(m["pfnet"]), 3)])
cells.sort(key=lambda c: -c[4])
json.dump({"cells": cells}, open(os.path.join(D, "mcx_live_cells.json"), "w"), indent=0)
print(len(cells))
