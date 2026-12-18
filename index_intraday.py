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


_CELLS_CACHE: dict = {}


def load_cells(path: str = CELLS_PATH) -> list:
    """Wired cells (nifty / sensex only, pooled PFnet > 1.00 strict). Missing or unreadable file = [] (engine idle).
    Parsed once per file version (path, mtime, size): the same-as-stocks list is ~7k cells, read every pass."""
    try:
        st = os.stat(path)
        key = (path, st.st_mtime_ns, st.st_size)
    except OSError:
        return []
    hit = _CELLS_CACHE.get("v")
    if hit is not None and hit[0] == key:
        return list(hit[1])
    rows = [c for c in _mx.load_cells(path)
            if c.get("sym") in SYMBOLS and c.get("symbol") == SYMBOLS[c["sym"]]]
    _CELLS_CACHE["v"] = (key, rows)
    return list(rows)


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
    x, why = _mx.step_bar(cell, st, o, h, l, c, ts, rule_on, flat_fn=flat_fn(close_min))
    if x is None and cell.get("exit") == "trailatr0" and not st.get("exit_next_open"):
        st["stop"] = max(st["stop"], st["best"] - st["R"])  # book "trail": k x ATR under the best close, armed at once
    return x, why


new_state = _mx.new_state
to_real = _mx.to_real
net_ret = _mx.net_ret


def family_specs(main_mod) -> dict:
    """Sweep families (B-2043 S1 cells) + one spec per stock-wired tag (same-as-stocks cells, family 'stk_*')."""
    out = _mx.family_specs(main_mod, sw=sweep())
    for _tag, r in stock_resolved(main_mod).items():
        out[(r["family"], r["variant"])] = (None, r["ls"], r["ss"])
    return out


def evaluate(specs: dict, cell: dict, df):
    return _mx.evaluate(specs, cell, df, sw=sweep())


def atr_last(df) -> float:
    return _mx.atr_last(df, sw=sweep())


# ---------------------------------------------------------------------------------------------------------------------
# B-2043 same-as-stocks (user 2026-12-18 "Yes / Same to same / As done for nifty 200 symbols"): NIFTY / SENSEX run every
# strategy the stock engines wire for the Nifty 200 symbols (registry pooled PFnet > 1.00 strict, is_wired), through the
# same main.py signal function the stock engine calls for that tag. One spec per stock tag (tag-specific params), keyed
# (family 'stk_<source>', variant = the stock tag). Real entry = the STOCK tag's own View 1 verdict (the cell carries
# registry_name = the stock registry row; nothing stored). A wired tag whose signal cannot run on an index series is
# counted with its reason (stock_unsupported_reason), never silently dropped.
import collections as _collections
import re as _re

BOOK_EXIT_MODE = {"fixed": "base", "tgt1r": "t1R", "tgt1d5r": "t1d5R", "tgt2r": "t2R", "tgt3r": "t3R",
                  "be05r": "be0d5R", "be1r": "be1R", "trail1r": "trailatr", "trail": "trailatr0",
                  "trail2pct": "trail2p", "trail5pct": "trail5p"}  # book789.EXIT_SPEC -> this engine's exit modes
STOCK_UNSUPPORTED_SOURCES = {  # container in main.py -> why its signal cannot run on a lone index series
    "BOOK_BENCH": "book bench family: signal is the stock vs the NIFTY bench; on the index it is the bench itself",
    "ONEIL_SWING_CELLS": "O'Neil cell: cross-sectional RS rank / 1w bars (1w is not an engine tf)",
    "ONEIL_DAILY_CELLS": "O'Neil cell: cross-sectional RS rank over the NSE universe",
    "MONTH_EFFECT_SHORT_CELLS": "NSE calendar month effect on a stock universe rank",
    "SECTOR_FADE_SHORT_CELLS": "needs the stock's NSE sector index",
    "SECTOR_ROT_CELLS": "cross-sectional sector-index rotation rank",
    "CHAN_GAP_LONG_CELLS": "cross-sectional top-N gap rank over the universe",
}
_FN_CACHE: "_collections.OrderedDict" = _collections.OrderedDict()
_FN_CACHE_MAX = 64
_RESOLVED = {"main": None, "map": None}


def _fp(df):
    """Content fingerprint of one frame (the engine re-slices the shared (symbol, tf) frame per cell)."""
    c = df["Close"]
    return (len(df), str(df.index[0]), str(df.index[-1]), float(c.iloc[0]), float(c.iloc[-1]))


def _memo(key, fn):
    hit = _FN_CACHE.get(key)
    if hit is None:
        hit = fn()
        _FN_CACHE[key] = hit
        while len(_FN_CACHE) > _FN_CACHE_MAX:
            _FN_CACHE.popitem(last=False)
    else:
        _FN_CACHE.move_to_end(key)
    return hit


def _bar(fn, window=320, warm=60):
    return ("bar", fn, window, warm)


def tag_atr_k(tag: str):
    """ATR stop multiple from the tag's params segment (atr6 -> 6.0, atr0d5 -> 0.5); None when the tag has none."""
    p = str(tag).split("__")
    if len(p) < 5:
        return None
    m = _re.search(r"(?:^|_)atr(\d+(?:d\d+)?)(?:_|$)", p[4])
    return float(m.group(1).replace("d", ".")) if m else None


def index_tag(tag: str, sym: str) -> str:
    """Stock tag -> this symbol's cell tag (grammar kept: the symbol joins the variant segment, as the sweep's cells)."""
    p = str(tag).split("__")
    p[1] = f"{p[1]}_{sym}"
    return "__".join(p)


def stock_resolved(m) -> dict:
    """{stock tag: {family, variant, dir, tf, atr_k, exit, ls, ss, source}} for every tag in the stock engines' cell
    containers whose signal runs on an index series. Built once per main module."""
    if _RESOLVED["main"] is m and _RESOLVED["map"] is not None:
        return _RESOLVED["map"]
    out = {}

    def put(tag, source, d, spec, k=None, mode="base", tf=None):
        p = str(tag).split("__")
        if len(p) < 5 or p[2] not in ("long", "short"):
            return
        tf = tf or p[3]
        k = tag_atr_k(tag) if k is None else float(k)
        if tf not in BAR_MIN or k is None or not k > 0:
            return
        d = d or p[2]
        out[tag] = {"family": f"stk_{source}", "variant": tag, "dir": d, "tf": tf, "atr_k": float(k), "exit": mode,
                    "ls": spec if d == "long" else ("none",), "ss": spec if d == "short" else "none",
                    "source": source}

    def tagged(container, source, fn, window=320):
        for t in list(getattr(m, container, ()) or ()):
            t = t[0] if isinstance(t, tuple) else t
            put(t, source, None, _bar(lambda w, _t=t: fn(w, _t), window))

    tagged("GAPFADE_CELLS", "gapfade", lambda w, t: m.gapfade_long_entry_signal(w, t))
    tagged("MACDDIV_LONG_CELLS", "macddiv", lambda w, t: m.macddiv_long_cell_signal(w, t), 400)
    tagged("CHAN_SHAPE_CELLS", "chan_shape", lambda w, t: m.chan_shape_long_entry_signal(w, t))
    tagged("CHAN_KALMAN_1D_CELLS", "chan_kalman_1d", lambda w, t: m.chan_kalman_1d_long_entry_signal(w, t))
    tagged("CHAN_KALMAN_1H_CELLS", "chan_kalman_1h", lambda w, t: m.chan_kalman_1h_long_entry_signal(w, t), 400)
    tagged("MINERVINI_LAB_LIVE_CELLS", "minervini_lab", lambda w, t: m.minervini_lab_live_entry_signal(w, t))
    tagged("BRK20_1H_LONG_CELLS", "brk20_1h", lambda w, t: m.brk20_1h_long_entry_signal(w, t), 400)
    tagged("ISLAND_SWING_TAGS", "island", lambda w, t: m.island_swing_entry_signal(w, t))
    tagged("ISLAND_SHORT_TAGS", "island", lambda w, t: m.island_short_entry_signal(w, t))
    tagged("ISLAND_ALL_TAGS", "island", lambda w, t: m.island_swing_entry_signal(w, t))
    for t, sig_t, a_ in getattr(m, "ISLAND_SHORT_SWING_CELLS", ()) or ():  # (tag, signal tag, ATR stop)
        put(t, "island", "short", _bar(lambda w, _s=sig_t: m.island_short_entry_signal(w, _s)), k=a_)
    tagged("GAP_AND_GO_EXITFAMILY_LIVE_CELLS", "gap_and_go_exitfamily",
           lambda w, t: m.gap_and_go_exitfamily_entry_signal(w, t))
    for t in getattr(m, "SWINGMINRR_SHORT_1H_CELLS", {}) or {}:
        put(t, "swingminrr_gate", "short", _bar(lambda w: m.swingminrr_gate_short_entry_signal(w), 400))
    tagged("ISLAND_LONG_4H_CELLS", "island_4h", lambda w, t: m._island_long_4h_signal(w, t))
    tagged("ISLAND_LONG_1H_CELLS", "island_1h", lambda w, t: m._island_long_1h_signal(w, t), 400)
    tagged("TRIDESC_ALL_TAGS", "tri_desc", lambda w, t: m.tri_desc_entry_signal(w, t))
    tagged("SWINGMINRR_TAGS", "swingminrr", lambda w, t: m.swingminrr_vcp_entry_signal(w, t, None))
    tagged("PL1D_CELLS", "pl1d", lambda w, t: m.pl1d_long_entry_signal(w, t))
    tagged("PL1D_SHORT_CELLS", "pl1d", lambda w, t: m.pl1d_short_entry_signal(w, t))
    tagged("PL1D_LONG_4H_CELLS", "pl1d_4h", lambda w, t: m._pl1d_long_4h_signal(w, t))
    tagged("CUP_CHEAT_1H_CELLS", "cup_cheat", lambda w, t: m.cup_cheat_3c_entry_signal(w, t), 400)
    tagged("ENVELOPE_1H_CELLS", "envelope", lambda w, t: m.envelope_fade_entry_signal(w, t), 400)
    tagged("ELDER_B3_ALL_TAGS", "elder_b3", lambda w, t: m.elder_b3_entry_signal(w, t))
    for src, d in (("BRK20_LONG_SWING_CELLS", "long"), ("BRK20_SHORT_SWING_CELLS", "short")):
        for t, a_, r_ in getattr(m, src, ()) or ():
            put(t, "brk20_min_rr", d, _bar(lambda w, _d=d, _a=a_, _r=r_: m.brk20_min_rr_entry_signal(w, _d, _a, _r)))
    for t in getattr(m, "TASUKI_SHORT_CELLS", ()) or ():
        put(t, "tasuki", "short", _bar(lambda w: m.tasuki_short_signal(w)))
    for src, d in (("CHAN_LONG_CELLS", "long"), ("CHAN_SHORT_CELLS", "short")):
        fn = m.chan_kalman_band_long_entry_signal if d == "long" else m.chan_kalman_band_short_entry_signal
        for t, (a_, ve, z) in (getattr(m, src, {}) or {}).items():
            tf_ = str(t).split("__")[3] if len(str(t).split("__")) > 3 else ""
            put(t, "chan_kalman_band", d,
                _bar(lambda w, _f=fn, _tf=tf_, _z=z, _ve=ve, _a=a_: _f(w, _tf, z=_z, ve=_ve, atr_mult=_a), 400), k=a_)
    for c in getattr(m, "_PATTERN_LIVE_CELLS", ()) or ():  # (tag, rule, hold, atr)
        put(c[0], "pattern", "long", _bar(lambda w, _r=c[1]: bool(_pattern_last(m, w).get(_r)), 10 ** 7, 120), k=c[3])
    for cells in (getattr(m, "BOOK_DAILY_CELLS", {}) or {}, getattr(m, "BOOK_BARS_CELLS", {}) or {}):
        for t, c in cells.items():
            mod, fam = c[0], c[1]
            if fam in getattr(mod, "BENCH_FAMILIES", ("ltcm_relval",)) or c[7] not in BOOK_EXIT_MODE:
                continue
            want = 1 if c[3] == "long" else -1
            put(t, "book", c[3], _bar(lambda w, _c=c, _w=want: _book_last(m, w, _c) == _w, 10 ** 7, 160),
                k=c[6], mode=BOOK_EXIT_MODE[c[7]], tf=c[4])
    _RESOLVED.update(main=m, map=out)
    return out


def _pattern_last(m, w) -> dict:
    """main.pattern_fresh_long_signals (the stock pattern engine's own last-bar call), once per frame."""
    return _memo(("pattern", _fp(w)), lambda: m.pattern_fresh_long_signals(w))


def _book_last(m, w, c) -> int:
    """main._book_precompute sig at the last bar (the stock book engine's _book_last_bar), once per frame x signal."""
    mod, fam, var, _d, tf, pval = c[:6]
    return _memo(("book", _fp(w), mod.__name__, fam, var, tf, pval),
                 lambda: int(m._book_precompute(w[["Open", "High", "Low", "Close", "Volume"]], c)["sig"][-1]))


def stock_unsupported_reason(m, tag: str) -> str:
    """Why a stock-wired tag has no index cell (counted by the generator, never a silent drop)."""
    p = str(tag).split("__")
    if len(p) < 5:
        return "legacy tag without the family__variant__dir__tf__params grammar (no ATR stop / tf to run)"
    if p[3] not in BAR_MIN:
        return f"tf {p[3]} is not an engine timeframe"
    for cells in (getattr(m, "BOOK_DAILY_CELLS", {}) or {}, getattr(m, "BOOK_BARS_CELLS", {}) or {}):
        c = cells.get(tag)
        if c is not None:
            if c[1] in getattr(c[0], "BENCH_FAMILIES", ("ltcm_relval",)):
                return STOCK_UNSUPPORTED_SOURCES["BOOK_BENCH"]
            return f"book exit '{c[7]}' has no engine exit mode"
    if any(c[0] == tag for c in getattr(m, "_PATTERN_LIVE_CELLS_FALLBACK", ()) or ()):
        return "fallback pattern cell: its rule is not in the live pattern cell list the stock engine evaluates"
    for src, why in STOCK_UNSUPPORTED_SOURCES.items():
        cont = getattr(m, src, None)
        if cont and (tag in cont or any(isinstance(x, tuple) and x and x[0] == tag for x in cont)):
            return why
    if _re.search(r"(?:^|_)top\d+(?:_|$)", p[4]):
        return STOCK_UNSUPPORTED_SOURCES["CHAN_GAP_LONG_CELLS"]
    if tag_atr_k(tag) is None:
        return "no ATR stop multiple in the tag (no SL to set)"
    return "no live signal adapter for this tag's container on an index series"
