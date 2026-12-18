"""B-2043 S1: NIFTY 50 and SENSEX category sweep (user 2026-12-17: "treat nifty50 and Sensex as symbols so that all
pfnet>1 strategies for all categories run for these two and pass view 1 viability rules").

Runs scripts/mcx_category_sweep.py unchanged in logic (the REAL main.py signal functions, the B-1907 exit sweep, the
View 1 gate, pooled PFnet across the two symbols) with an NSE index session instead of the MCX one:

  symbols   nifty = ^NSEI, sensex = ^BSESN (Yahoo index series; the option leg is chosen live, not here)
  session   09:15 - 15:30 IST, Mon-Fri (NSE close; the live engine reads the B-2020 exchange calendar)
  entry     no bar starting at or after close - 20 min (15:10 IST)
  flatten   every family and every timeframe is sold the SAME day (user decision "always sold the same day"):
            5m/15m/1h at the close of the last bar ending by close - 10 min (15:20 IST);
            4h at the close of the day's last bucket (15:30, a 10-minute-late proxy: buckets are 09:15 and 13:15);
            1d = entry at the day's open, exit at that day's close (same proxy).
  cost      main.ROUND_TRIP_COST_PCT (0.8%), as every sweep.

Research only: no Kotak, no orders, no DB. Writes the full JSON (--out) and a compact file (--compact-out) holding the
pooled keys with PFnet > 1.00 and their per-symbol cells, small enough to commit.
"""
import argparse
import json
import math
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import mcx_category_sweep as m  # noqa: E402

NSE_CLOSE_MIN = 15 * 60 + 30
SYMS = {"nifty": "^NSEI", "sensex": "^BSESN"}
FLAT_MIN = NSE_CLOSE_MIN - 10
ENTRY_CUTOFF = NSE_CLOSE_MIN - 20
UNIVERSE = "nse_index_nifty50_sensex"
RUN_REF = ".github/workflows/index-category-sweep.yml"


def same_day_bounds(idx, tf):
    """(flat_i, entry_ok) for the NSE index session. See the module docstring for the per-timeframe flatten."""
    idx = pd.DatetimeIndex(idx)
    n = len(idx)
    if tf == "1d":
        return np.arange(n, dtype=int), np.ones(n, dtype=bool)
    day = idx.normalize().asi8
    mins = np.asarray(idx.hour * 60 + idx.minute)
    if tf == "4h":
        ends_ok = np.ones(n, dtype=bool)  # last bucket of the day = the flatten bar (close proxy)
    else:
        ends_ok = mins + m.BAR_MIN[tf] <= FLAT_MIN
    flat_i = np.full(n, -1, dtype=int)
    start = 0
    while start < n:
        end = start
        while end + 1 < n and day[end + 1] == day[start]:
            end += 1
        ok = np.nonzero(ends_ok[start:end + 1])[0]
        if len(ok):
            flat_i[start:end + 1] = start + int(ok[-1])
        start = end + 1
    entry_ok = (mins < ENTRY_CUTOFF) & (np.arange(n) <= flat_i) & (flat_i >= 0)
    return flat_i, entry_ok


def apply_index_profile(mod=None):
    """Rebind the MCX sweep's session globals to the NSE index profile (functions read them at call time).
    B-2043 S2: mod = another loaded copy of mcx_category_sweep.py (the live index engine's own instance); default m."""
    m = mod or globals()["m"]
    m.SYMS = dict(SYMS)
    m.DROPPED_SYMS = {}
    m.POOL_ONLY_SYMS = {}  # B-2044: Brent is a crude-only pool proxy
    m.SESSION_OPEN_MIN = 9 * 60 + 15
    m.SESSION_END_MIN = NSE_CLOSE_MIN
    m.INTRADAY_FLAT_MIN = FLAT_MIN
    m.ENTRY_CUTOFF_MIN = ENTRY_CUTOFF
    m.INTRADAY_TFS = tuple(m.TF_ORDER)
    m.SAME_DAY_ALL = True
    m.UNIVERSE = UNIVERSE
    m.RUN_REF = RUN_REF
    m.intraday_bounds = same_day_bounds


def compact(out):
    """Pooled keys with PFnet > 1.00 (strict) and their per-symbol cells."""
    keep = {k: g for k, g in out["pooled"].items() if g.get("gt1")}
    cells = {t: c for t, c in out["cells"].items() if c.get("pooled_key") in keep}
    return {"meta": out["meta"], "summary": out["summary"], "pooled_gt1": keep, "cells": cells,
            "skipped": out["skipped"]}


def _dump(obj, path):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, separators=(",", ":"),
                  default=lambda x: None if isinstance(x, float) and not math.isfinite(x) else str(x))


def main_run(argv=None):
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--out", default="docs/index_category_sweep_results.json")
    ap.add_argument("--compact-out", default="")
    a, rest = ap.parse_known_args(argv)
    apply_index_profile()
    out = m.main_run(rest + ["--out", a.out])
    out["meta"].update({"session_ist": "09:15-15:30", "intraday_flatten_ist": "15:20 (4h/1d: day close proxy)",
                        "entry_cutoff_ist": "15:10", "same_day_all": True, "max_hold_bars": None,
                        "registry_metrics_common": {"universe": UNIVERSE, "run_ref": RUN_REF,
                                                    "asset_class": "options", "category": "index_options"}})
    _dump(out, a.out)
    if a.compact_out:
        _dump(compact(out), a.compact_out)
    return out


if __name__ == "__main__":
    main_run()
