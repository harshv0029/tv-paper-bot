"""B-2043 S2/S3 (user 2026-12-18 "Build step 2 and 3 for nifty sensex now"): NIFTY 50 (^NSEI) and SENSEX (^BSESN)
traded as symbols by every category-sweep cell with pooled PFnet > 1.00 (strict), as a PAPER twin + a real option leg.

The cells come from the B-2043 S1 index category sweep (scripts/index_category_sweep.py) through
scripts/gen_index_intraday_cells.py into docs/index_intraday_cells.json. A missing / empty file = no cells = no trades.

Signal and exit logic is the MCX engine's (mcx_intraday.py: same adapters, same mirror convention for shorts, same
B-1907 exit modes), run on this engine's OWN copy of the sweep module with the NSE index session applied
(index_category_sweep.apply_index_profile), so the MCX engine's module, CTX and session are never touched.

Session (user decision "always sold the same day"): every cell is same-day. The close comes from the B-2020 exchange
calendar (main.nse_session_today: special session or the regular 15:30 close; a tick-only day falls back to
kotak_real_orders.nse_cas_start_min), never past 15:30 IST. No entry from close - 20 min (15:10 IST); the paper twin
and its real leg are sold at close - 10 min (15:20 IST) at the latest.
"""
from __future__ import annotations

import importlib.util
import os
import sys

import mcx_intraday as _mx

_HERE = os.path.dirname(os.path.abspath(__file__))
CELLS_PATH = os.path.join(_HERE, "docs", "index_intraday_cells.json")
SWEEP_PATH = os.path.join(_HERE, "scripts", "mcx_category_sweep.py")
PROFILE_PATH = os.path.join(_HERE, "scripts", "index_category_sweep.py")

SYMBOLS = {"nifty": "^NSEI", "sensex": "^BSESN"}
LIVE_FETCH = {"5m": ("5m", "5d"), "15m": ("15m", "15d"), "1h": ("1h", "120d"), "4h": ("1h", "180d"), "1d": ("1d", "2y")}
BAR_MIN = {"5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}
SESSION_OPEN_MIN = 9 * 60 + 15
LATEST_CLOSE_MIN = 15 * 60 + 30  # never past 15:30 IST
ENTRY_BEFORE_CLOSE = 20  # last entry close - 20 min (15:10 IST)
EXIT_BEFORE_CLOSE = 10   # sell at close - 10 min (15:20 IST)

_SWEEP = None


def sweep():
    """This engine's own copy of mcx_category_sweep.py with the NSE index profile applied (loaded once)."""
    global _SWEEP
    if _SWEEP is None:
        spec = importlib.util.spec_from_file_location("index_category_sweep_live_core", SWEEP_PATH)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        pspec = importlib.util.spec_from_file_location("index_category_sweep_live_profile", PROFILE_PATH)
        prof = importlib.util.module_from_spec(pspec)
        saved = list(sys.path)
        try:
            pspec.loader.exec_module(prof)  # it puts scripts/ on sys.path for its own import; undone below
        finally:
            sys.path[:] = saved
        prof.apply_index_profile(mod)
        _SWEEP = mod
    return _SWEEP


def load_cells(path: str = CELLS_PATH) -> list:
    """Wired cells (nifty / sensex only, pooled PFnet > 1.00 strict). Missing or unreadable file = [] (engine idle)."""
    return [c for c in _mx.load_cells(path)
            if c.get("sym") in SYMBOLS and c.get("symbol") == SYMBOLS[c["sym"]]]


def is_intraday(cell: dict) -> bool:
    return True  # user decision: every index cell is sold the same day


def entry_cutoff_min(close_min: int) -> int:
    return min(int(close_min), LATEST_CLOSE_MIN) - ENTRY_BEFORE_CLOSE


def exit_min(close_min: int) -> int:
    return min(int(close_min), LATEST_CLOSE_MIN) - EXIT_BEFORE_CLOSE


def bar_mins(ts) -> int:
    return int(ts.hour) * 60 + int(ts.minute)


def is_flat_bar(ts, tf: str, close_min: int = LATEST_CLOSE_MIN) -> bool:
    """5m/15m/1h: last bar of the day that ends by close - 10 min (the sweep's flat_i). 4h / 1d have no flat bar
    here: the engine sells them by the clock at close - 10 min (the sweep's day-close proxy)."""
    if tf not in ("5m", "15m", "1h"):
        return False
    m, b, f = bar_mins(ts), BAR_MIN[tf], exit_min(close_min)
    return m + b <= f < m + 2 * b


def entry_bar_ok(ts, tf: str, close_min: int = LATEST_CLOSE_MIN) -> bool:
    """Entry bar starts before close - 20 min; an intraday bar must also end by close - 10 min (sweep entry_ok)."""
    if tf == "1d":
        return True
    m = bar_mins(ts)
    if m >= entry_cutoff_min(close_min):
        return False
    return tf == "4h" or m + BAR_MIN[tf] <= exit_min(close_min)


def flat_fn(close_min: int = LATEST_CLOSE_MIN):
    """step_bar hook: the index end-bar rule for this day's close."""
    def fn(ts, tf):
        return "idx_flat_close_minus_10" if is_flat_bar(ts, tf, close_min) else None
    return fn


def step_bar(cell: dict, st: dict, o, h, l, c, ts, rule_on=None, close_min: int = LATEST_CLOSE_MIN):
    return _mx.step_bar(cell, st, o, h, l, c, ts, rule_on, flat_fn=flat_fn(close_min))


new_state = _mx.new_state
to_real = _mx.to_real
net_ret = _mx.net_ret


def family_specs(main_mod) -> dict:
    return _mx.family_specs(main_mod, sw=sweep())


def evaluate(specs: dict, cell: dict, df):
    return _mx.evaluate(specs, cell, df, sw=sweep())


def atr_last(df) -> float:
    return _mx.atr_last(df, sw=sweep())
