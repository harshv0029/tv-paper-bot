"""B-2023 (user 2026-12-16 "Build the remaining now"): MCX intraday / swing / multi-day PAPER engine.

PAPER ONLY: no Kotak order call. Runs the cells that the MCX category sweep (scripts/mcx_category_sweep.py, run on
GitHub Actions) found with pooled PFnet > 1.00 (strict), listed in docs/mcx_intraday_cells.json by
scripts/gen_mcx_intraday_cells.py. The signal and exit code is the sweep's own (same adapters, same mirror convention for
shorts, same B-1907 exit modes), applied bar by bar on completed COMEX-proxy bars, so paper matches the backtest.

Trade space: longs on the real series, shorts on the mirror series (1/price), exactly as the sweep. Net return per trade
= exit/entry - 1 - cost in trade space (short: entry/exit - 1 - cost in real prices).
"""
from __future__ import annotations

import importlib.util
import json
import math
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
CELLS_PATH = os.path.join(_HERE, "docs", "mcx_intraday_cells.json")
SWEEP_PATH = os.path.join(_HERE, "scripts", "mcx_category_sweep.py")

# live fetch windows per tf (enough bars for MIN_BARS + the 320-bar signal window, kept small for bandwidth)
LIVE_FETCH = {"5m": ("5m", "5d"), "15m": ("15m", "15d"), "1h": ("1h", "120d"), "4h": ("1h", "180d"), "1d": ("1d", "2y")}
BAR_MIN = {"5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}
SESSION_OPEN_MIN = 9 * 60
SESSION_END_MIN = 23 * 60 + 30
INTRADAY_FLAT_MIN = 23 * 60
ENTRY_CUTOFF_MIN = 22 * 60 + 30

_SWEEP = None


def sweep():
    """The sweep script as a module (loaded once). Its adapters call main.py's real signal functions."""
    global _SWEEP
    if _SWEEP is None:
        spec = importlib.util.spec_from_file_location("mcx_category_sweep_live", SWEEP_PATH)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _SWEEP = mod
    return _SWEEP


def load_cells(path: str = CELLS_PATH) -> list:
    """Wired cells: [{tag, family, variant, sym, symbol, dir, tf, category, atr_k, exit, pooled_pfnet, ...}].
    Missing or unreadable file = no cells (engine idle, never a guess)."""
    try:
        with open(path) as f:
            rows = json.load(f).get("cells") or []
    except Exception:
        return []
    out = []
    for r in rows:
        try:
            if r["dir"] in ("long", "short") and r["tf"] in BAR_MIN and float(r["pooled_pfnet"]) > 1.0:
                out.append(r)
        except Exception:
            continue
    return out


def is_intraday(cell: dict) -> bool:
    return cell.get("category") in ("buy", "short") and cell.get("tf") in ("5m", "15m", "1h")


def max_hold(cell: dict):
    return None if is_intraday(cell) else sweep().MAX_HOLD.get(cell["tf"])


def bar_mins(ts) -> int:
    return int(ts.hour) * 60 + int(ts.minute)


def is_flat_bar(ts, tf: str) -> bool:
    """Last bar of the IST day that ends by 23:00 (the sweep's flat_i)."""
    m, b = bar_mins(ts), BAR_MIN[tf]
    return m + b <= INTRADAY_FLAT_MIN < m + 2 * b


def entry_bar_ok(ts, tf: str) -> bool:
    """Intraday entry bar: starts before 22:30 IST and ends by 23:00 IST (sweep entry_ok)."""
    m = bar_mins(ts)
    return m < ENTRY_CUTOFF_MIN and m + BAR_MIN[tf] <= INTRADAY_FLAT_MIN


def new_state(cell: dict, entry_t: float, atr_v: float) -> dict:
    """Open-trade state in trade space (same arithmetic as sweep.simulate)."""
    sw = sweep()
    k, mode = float(cell["atr_k"]), cell["exit"]
    R = k * atr_v
    tgt_r = sw.TARGET_R.get(mode)
    return {"e": entry_t, "R": R, "stop": entry_t - R, "tgt": entry_t + tgt_r * R if tgt_r else None,
            "best": entry_t, "bars": 0, "exit_next_open": False}


def step_bar(cell: dict, st: dict, o: float, h: float, l: float, c: float, ts, rule_on=None, flat_fn=None):
    """Advance one completed bar (trade space). Returns (exit_price_t, reason) or (None, None); mutates st.
    Order is exactly sweep.simulate: pending rule exit -> stop -> target -> end bar -> rule -> trail updates.
    B-2043: flat_fn(ts, tf) -> reason or None replaces the MCX end-bar rule (index engine: its own NSE session);
    None (every MCX caller) keeps the MCX rule unchanged."""
    sw = sweep()
    mode = cell["exit"]
    if st.get("exit_next_open"):
        return o, "rule_exit"
    st["bars"] += 1
    if l <= st["stop"]:
        return min(st["stop"], o), "stop"
    if st["tgt"] is not None and h >= st["tgt"]:
        return max(st["tgt"], o), "target"
    if flat_fn is not None:
        why = flat_fn(ts, cell["tf"])
        if why:
            return c, why
    elif is_intraday(cell):
        if is_flat_bar(ts, cell["tf"]):
            return c, "intraday_flat_2300"
    else:
        mh = max_hold(cell)
        if mh and st["bars"] >= int(mh):
            return c, "max_hold"
    if rule_on is False:
        st["exit_next_open"] = True
        return None, None
    st["best"] = max(st["best"], c)
    e, R = st["e"], st["R"]
    be_r, tr_p = sw.BE_R.get(mode), sw.TRAIL_PCT.get(mode)
    if be_r and h >= e + be_r * R:
        st["stop"] = max(st["stop"], e)
    if mode == "trailatr" and st["best"] >= e + R:
        st["stop"] = max(st["stop"], st["best"] - R)
    if tr_p:
        st["stop"] = max(st["stop"], st["best"] * (1 - tr_p))
    return None, None


def to_real(px_t: float, direction: str) -> float:
    return 1.0 / px_t if direction == "short" else px_t


def net_ret(entry_t: float, exit_t: float, cost: float) -> float:
    return exit_t / entry_t - 1 - cost


def family_specs(main_mod, sw=None) -> dict:
    """(family, variant slug) -> (Fam, long_spec, short_spec), built once from main.py via the sweep.
    B-2043: sw = another sweep instance (index engine, own CTX); None = the MCX instance."""
    sw = sw or sweep()
    fams, _ = sw.build_families(main_mod, max_tags=10 ** 6)
    out = {}
    for fam in fams:
        for variant, ls, ss in fam.variants:
            out[(fam.name, sw.slug(variant))] = (fam, ls, ss)
    return out


def _last_fired(spec, df, tf, sw=None):
    """(fired on the last bar, flag array or None). 'bar' specs run only on the last window (live cost)."""
    sw = sw or sweep()
    n = len(df)
    if spec[0] == "bar":
        _, fn, window, warm = spec
        if n <= warm:
            return False, None
        return bool(sw.fired(fn(df.iloc[max(0, n - window): n]))), None
    sig, flag = sw.signal_indices(spec, df, tf)
    return bool(len(sig) and int(sig[-1]) == n - 1), flag


def evaluate(specs: dict, cell: dict, df, sw=None):
    """On COMPLETED bars df (real series): (fired_on_last_bar, src_df trade space, rule flag array or None).
    Same direction logic as sweep.run_sweep. B-2043: sw = the index engine's own sweep instance (None = MCX)."""
    sw = sw or sweep()
    key = (cell["family"], cell["variant"])
    if key not in specs:
        raise KeyError(f"family/variant not in main.py: {key}")
    _fam, ls, ss = specs[key]
    tf, d = cell["tf"], cell["dir"]
    mdf = sw.mirror(df)
    if d == "long" and ls == ("mirror_of_short",):
        f, _ = _last_fired(ss, mdf, tf, sw)
        return f, df, None
    if d == "long":
        f, flag = _last_fired(ls, df, tf, sw)
        return f, df, flag
    if ss is None:
        f, flag = _last_fired(ls, mdf, tf, sw)
        return f, mdf, flag
    if ss == "none":
        return False, mdf, None
    f, _ = _last_fired(ss, df, tf, sw)
    return f, mdf, None


def atr_last(df, sw=None) -> float:
    v = (sw or sweep()).atr14(df)
    x = float(v[-1]) if len(v) else float("nan")
    return x if math.isfinite(x) and x > 0 else float("nan")
