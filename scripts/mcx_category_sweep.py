"""B-2023: MCX category sweep. The bot's NSE strategy families (intraday BUY, intraday SHORT, SWING, SWING-SHORT and the
other multi-day families) run on MCX proxies exactly as if each proxy were one more NSE stock, through the REAL main.py
signal functions, a B-1907 exit sweep and the View 1 viability gate. Research only: no Kotak, no orders, no DB.

Symbols (user scope 2026-12-15, "treat gold silver crude and natural gas as the symbol of nifty"): GC=F gold, SI=F
silver, CL=F crude, NG=F natural gas (Yahoo proxies, as scripts/mcx_strategy_sweep.py). HG=F / ALI=F are dropped by that
scope and listed under `skipped`.

Session: bars are converted to Asia/Kolkata and only those starting inside the MCX session 09:00-23:30 IST, Mon-Fri, are
kept. Intraday categories (buy / short) enter no later than a bar starting before 22:30 IST and are force-closed at the
close of the last bar that ends by 23:00 IST, on the entry day (no intraday position is carried overnight). 1d bars are
Yahoo daily bars (no clock time, kept as is). 4h = the session-filtered 1h bars resampled in 4h buckets anchored at
09:00 IST each day.

Signals: every family calls the real main.py function on the series (whole-series functions once; last-bar functions
on a rolling window ending at each bar, so no future bar is visible). Short = the family's own short rule where main.py
has one, else the long rule run on the mirror series 1/P (mirror(), as the template). Every trade is simulated on the
series it was signalled on (the mirror for shorts), so a short's return is P_entry / P_exit - 1 (template convention).
Entry = next bar open after the signal bar. Cost = main.ROUND_TRIP_COST_PCT (0.8%) off every trade.

Exit sweep (CLAUDE.md B-1907/B-1908): ATR(14) stop k in KS x one exit mode from MODES:
  base     stop + the family rule exit (flag families: flag drops -> next open; event families: max hold bars)
  t1R..t3R stop + R target (R = k x ATR at the signal bar)
  be0d5R/be1R  stop moves to entry once the high reaches entry + 0.5R / 1R
  trailatr     trail k x ATR(entry) under the best close, armed once the best close reaches 1R
  trail2p/5p   trail 2% / 5% under the best close
Every mode keeps the max hold (multi-day) or the 23:00 IST flatten (intraday). Combinations are NOT cross-multiplied
(target x breakeven x trail), which bounds the grid at len(KS) x len(MODES) = 50 exit cells per entry rule.

Cell cap (runtime bound, one runner < ~5 h): at most --max-tags entry rules per family (default 3, the family's own
priority order in main.py; identical signal sets are collapsed), and each family runs on its native timeframe(s) plus
DEFAULT_EXTRA_TFS; flag families (add_strategy_signal) run on all five. --family / --sym / --tf filter for a matrix split;
--budget-min stops new work at the budget and writes what is done (the rest is listed in `skipped`).

Viability (user 2026-12-15 "pass them through viability gate"): each cell gets a strategy_registry.Metrics-shaped dict;
`registry_viable` = strategy_registry.StrategyDef(...).is_viable() on it (PFnet > PFNET_LIVE_FLOOR at the product cost)
and `view1_viable` = the newest View 1 stack definition in docs/viable_stack.json (main._stack_slots, the 3-factor
predicate of main._names_meeting_criteria: pf_min <= PFnet <= pf_max, n >= min_trades, avg_held_hrs <= max_hold_hrs, any
enabled slot). Both are derived here at read time and only reported in the output; nothing is stored in any registry.
`pooled_pfnet` pools the same family x variant x dir x tf x exit across the four symbols (sum of winning net returns /
sum of losing net returns) and `pooled_gt1` is the strict > 1.00 wiring condition.

Output: docs/mcx_category_sweep_results.json (or --out).
"""
import argparse
import json
import math
import os
import re
import sys
import time
import warnings

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

SYMS = {"gc": "GC=F", "si": "SI=F", "cl": "CL=F", "ng": "NG=F"}
DROPPED_SYMS = {"hg": "HG=F", "ali": "ALI=F"}
TFS = {"5m": ("5m", "60d"), "15m": ("15m", "60d"), "1h": ("1h", "730d"), "4h": ("1h", "730d"), "1d": ("1d", "max")}
# B-2044 (user 2026-12-18 "more sample, better pfnet n hold time"): 1d reads Yahoo's full daily history ("max", ~2000 on),
# not 5y. Intraday tfs keep Yahoo's caps but are merged with our own recorded bars (RECORDED_DIR, written daily by
# scripts/collect_proxy_candles.py), so their history grows past 60d / 730d every day.
RECORDED_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs", "intraday", "proxy")
# B-2044: pool-only proxies add trades to the pooled PFnet / hold of every pooled key, but never become a cell of their
# own (no MCX contract is traded for them). Brent (BZ=F) is the second crude series.
POOL_ONLY_SYMS = {"bz": "BZ=F"}
SHRINK_PRIOR_N = 10  # B-2044 report-only: pseudo-trades pulling a small sample's pooled PFnet toward 1.00
TF_ORDER = ("5m", "15m", "1h", "4h", "1d")
INTRADAY_TFS = ("5m", "15m", "1h")
BAR_MIN = {"5m": 5, "15m": 15, "1h": 60, "4h": 240}
KS = (0.5, 1.0, 1.5, 2.5, 4.0)
MODES = ("base", "t1R", "t1d5R", "t2R", "t3R", "be0d5R", "be1R", "trailatr", "trail2p", "trail5p")
TARGET_R = {"t1R": 1.0, "t1d5R": 1.5, "t2R": 2.0, "t3R": 3.0}
BE_R = {"be0d5R": 0.5, "be1R": 1.0}
TRAIL_PCT = {"trail2p": 0.02, "trail5p": 0.05}
MAX_HOLD = {"1d": 20, "4h": 30, "1h": 40, "15m": 60, "5m": 120}  # multi-day rule exit (bars); intraday also flattens
SESSION_OPEN_MIN = 9 * 60
SESSION_END_MIN = 23 * 60 + 30
INTRADAY_FLAT_MIN = 23 * 60
ENTRY_CUTOFF_MIN = 22 * 60 + 30
SAME_DAY_ALL = False  # B-2043: scripts/index_category_sweep.py sets True (every family/tf flattens the same day)
MIN_BARS = 200
DEFAULT_MAX_TAGS = 3
DEFAULT_EXTRA_TFS = {"1d": ("4h",), "1h": ("4h",), "4h": ("1d",)}  # native tf -> extra tfs run by default
COST = 0.008  # = main.ROUND_TRIP_COST_PCT / 100; main_run() re-reads it from main
UNIVERSE = "mcx_proxy_gc_si_cl_ng"
RUN_REF = ".github/workflows/mcx-category-sweep.yml"
CTX = {}  # per (symbol, tf) context for adapters that need a second frame (chan_gap: the symbol's 1d bars)
TAG_RE = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)*__[a-z0-9]+(?:_[a-z0-9]+)*__(long|short)__(5m|15m|1h|4h|1d)"
                    r"__[a-z0-9]+(?:_[a-z0-9]+)*__v1$")

# Families main.py runs on NSE stocks that need inputs an MCX proxy series does not have (never faked).
NSE_ONLY_SKIPS = {
    "month_effect_short": "NSE calendar month effect (MONTH_EFFECT_SHORT_MONTH on the NSE trading calendar)",
    "sector_fade_short": "needs the stock's NSE sector index",
    "sector_rot": "needs NSE sector-index rotation ranks",
    "news_event": "needs NSE corporate news / announcements",
    "idea4": "needs NSE index closes for the relative-strength leg",
    "oneil_rsscreen": "cross-sectional RS rank over the NSE universe",
    "oneil_leaders": "cross-sectional RS leaders over the NSE universe + ^NSEI",
    "oneil_ext": "O'Neil extension families need the RS line vs ^NSEI",
    "book_bench_families": "book families in BENCH_FAMILIES need the NSE bench index",
    "options_single_leg_view6": "F&O option chain (ATM +-10 strikes, most-traded contracts)",
    "options_multi_leg_view7": "F&O option chain",
    "fut_hedge_view8_9": "NSE stock futures + option hedge legs",
    "delivery_pct_filters": "NSE delivery % (bhavcopy)",
    "breadth_filters": "NSE market breadth",
    "fvg3c": "research-stage in main.py (fvg3c_entry_signal not called by any live path)",
    "snd_zone": "research-stage in main.py (not called by any live path)",
    "dmi": "research-stage in main.py (not called by any live path)",
    "pnf": "research-stage in main.py (not called by any live path)",
    "intraday_gates": "the intraday engines' liquidity gate and lower-circuit guard (NSE INR turnover / circuit bands) "
                      "are not applied to range_engine / trend_engine; trend_engine runs with index_closes=None",
}


# ------------------------------------------------------------------------------------------------ data + session
def mirror(df):
    m = df.copy()
    m["Open"], m["Close"] = 1 / df["Open"], 1 / df["Close"]
    m["High"], m["Low"] = 1 / df["Low"], 1 / df["High"]
    return m


def to_ist_index(idx):
    idx = pd.DatetimeIndex(idx)
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    return idx.tz_convert("Asia/Kolkata")


def session_filter(df):
    """Bars whose start lies inside 09:00-23:30 IST, Mon-Fri. Index -> tz-naive IST; `Date` column -> tz-aware IST
    (main.add_strategy_signal reads df["Date"])."""
    ist = to_ist_index(df.index)
    mins = ist.hour * 60 + ist.minute
    keep = (ist.weekday < 5) & (mins >= SESSION_OPEN_MIN) & (mins < SESSION_END_MIN)
    out = df.loc[keep].copy()
    ist = ist[keep]
    out.index = ist.tz_localize(None)
    out["Date"] = ist
    return out


def resample_4h(df1h):
    """Session-filtered 1h -> 4h buckets anchored at 09:00 IST per day (09:00, 13:00, 17:00, 21:00)."""
    if df1h.empty:
        return df1h
    idx = df1h.index
    day = idx.normalize()
    mins = (idx - day) / pd.Timedelta(minutes=1)
    bucket = day + pd.to_timedelta(SESSION_OPEN_MIN + ((mins - SESSION_OPEN_MIN) // 240) * 240, unit="m")
    g = df1h.groupby(bucket)
    out = pd.DataFrame({"Open": g["Open"].first(), "High": g["High"].max(), "Low": g["Low"].min(),
                        "Close": g["Close"].last(), "Volume": g["Volume"].sum()})
    out.index = pd.DatetimeIndex(out.index)
    out["Date"] = out.index.tz_localize("Asia/Kolkata")
    return out


def prep_daily(df):
    out = df.copy()
    out.index = pd.DatetimeIndex(pd.to_datetime(out.index)).tz_localize(None).normalize()
    out = out[out.index.weekday < 5]
    out["Date"] = out.index.tz_localize("UTC")
    return out


def recorded_path(sym, iv, root=None):
    slug_ = "".join(ch if ch.isalnum() else "_" for ch in sym)
    return os.path.join(root or RECORDED_DIR, iv, f"{slug_}.csv.gz")


def load_recorded(sym, iv, root=None):
    """Our own recorded bars (UTC ts, o/h/l/c/v) as a tz-aware UTC OHLCV frame; empty frame when none (B-2044)."""
    p = recorded_path(sym, iv, root)
    if not os.path.exists(p):
        return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])
    r = pd.read_csv(p)
    df = pd.DataFrame({"Open": r["o"].values, "High": r["h"].values, "Low": r["l"].values, "Close": r["c"].values,
                       "Volume": r["v"].values}, index=pd.DatetimeIndex(pd.to_datetime(r["ts"], utc=True)))
    return df


def merge_recorded(df, rec):
    """Yahoo bars + recorded bars, de-duplicated on timestamp (Yahoo wins), sorted (B-2044)."""
    if rec is None or rec.empty:
        return df
    idx = pd.DatetimeIndex(df.index)
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    df = df.copy()
    df.index = idx.tz_convert("UTC")
    out = pd.concat([rec, df])
    out = out[~out.index.duplicated(keep="last")].sort_index()
    return out


def fetch(sym, tf):
    import yfinance as yf
    iv, per = TFS[tf]
    df = yf.download(sym, period=per, interval=iv, auto_adjust=True, progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.dropna()[["Open", "High", "Low", "Close", "Volume"]]
    if iv != "1d":
        df = merge_recorded(df, load_recorded(sym, iv))  # B-2044
    if tf == "1d":
        return prep_daily(df)
    df = session_filter(df)
    return resample_4h(df) if tf == "4h" else df


def intraday_bounds(idx, tf):
    """(flat_i, entry_ok): flat_i[i] = index of the last bar on bar i's IST day that ends by 23:00 IST (-1 if none);
    entry_ok[i] = bar i may be an entry bar (starts before 22:30 IST and is not after that day's flatten bar)."""
    idx = pd.DatetimeIndex(idx)
    n = len(idx)
    day = idx.normalize().asi8
    mins = np.asarray(idx.hour * 60 + idx.minute)
    ends_ok = mins + BAR_MIN[tf] <= INTRADAY_FLAT_MIN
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
    entry_ok = (mins < ENTRY_CUTOFF_MIN) & (np.arange(n) <= flat_i) & (flat_i >= 0)
    return flat_i, entry_ok


# ------------------------------------------------------------------------------------------------ simulation
def atr14(df, n=14):
    pc = df["Close"].shift(1)
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n).mean().to_numpy(float)


def simulate(o, h, l, c, a, sig_idx, k, mode, max_hold=None, flat_i=None, entry_ok=None, rule=None, cost=None,
             day=None):
    """Long trades on the given series (shorts pass the mirror). One position at a time. Returns [(net_ret, i, j)].
    sig_idx = sorted signal bar indices; entry at the next bar's open. rule = bool array, True while the rule wants
    to stay in (exit at the next open once it is False; 'base' and every mode keep it). Intraday (flat_i given): the
    entry bar must be the signal bar's day and entry_ok; exit no later than the close of flat_i[entry]."""
    cost = COST if cost is None else cost
    n = len(c)
    out, last_exit = [], -1
    tgt_r, be_r, tr_p = TARGET_R.get(mode), BE_R.get(mode), TRAIL_PCT.get(mode)
    for s in sig_idx:
        s = int(s)
        i = s + 1
        if s < last_exit or i >= n:
            continue
        if flat_i is not None:
            if not entry_ok[i] or (day is not None and day[i] != day[s]):
                continue
            end = int(flat_i[i])
        else:
            end = n - 1 if not max_hold else min(n - 1, i + int(max_hold) - 1)
        av = a[s]
        if not np.isfinite(av) or av <= 0:
            continue
        e = o[i]
        if not (np.isfinite(e) and e > 0):
            continue
        R = k * av
        stop = e - R
        tgt = e + tgt_r * R if tgt_r else None
        best = e
        x = None
        j = i
        while True:
            if l[j] <= stop:
                x = min(stop, o[j]); break
            if tgt is not None and h[j] >= tgt:
                x = max(tgt, o[j]); break
            if j >= end:
                x = c[j]; break
            if rule is not None and not rule[j]:
                j += 1; x = o[j]; break
            best = max(best, c[j])
            if be_r and h[j] >= e + be_r * R:
                stop = max(stop, e)
            if mode == "trailatr" and best >= e + R:
                stop = max(stop, best - R)
            if tr_p:
                stop = max(stop, best * (1 - tr_p))
            j += 1
        out.append((float(x / e - 1 - cost), i, j))
        last_exit = j
    return out


def stats(trades, tf, cost=None):
    """Template stats + registry-unit hold (market hours, strategy_registry.market_hours_per_bar) and pooling sums."""
    import strategy_registry as sr
    cost = COST if cost is None else cost
    if not trades:
        return None
    r = np.array([t[0] for t in trades])
    bars = np.array([t[2] - t[1] + 1 for t in trades], float)
    w, L = r[r > 0].sum(), -r[r < 0].sum()
    rg = r + cost
    gg, gl = rg[rg > 0].sum(), -rg[rg < 0].sum()
    hrs = float(bars.mean()) * sr.market_hours_per_bar(tf)
    days = hrs / sr.TRADING_HOURS_PER_DAY
    avg = 100 * float(r.mean())
    return {"n": int(len(r)), "win_pct": round(100 * float((r > 0).mean()), 1),
            "pfnet": round(float(w / L), 3) if L > 0 else None,
            "pfgross": round(float(gg / gl), 3) if gl > 0 else None,
            "net_return_pct": round(100 * float(r.sum()), 3), "avg_net_pct": round(avg, 4),
            "avg_held_bars": round(float(bars.mean()), 2), "avg_held_hrs": round(hrs, 3),
            "ret_per_day_pct": round(avg / max(days, 1.0), 4),
            "sum_win": round(100 * float(w), 4), "sum_loss": round(100 * float(L), 4)}


# ------------------------------------------------------------------------------------------------ viability
def load_view1_slots(path="docs/viable_stack.json"):
    """Enabled slots of the newest View 1 stack entry, parsed by main._stack_slots. [] when unreadable."""
    import main
    try:
        with open(path) as f:
            st = json.load(f).get("stack") or []
        if not st:
            return []
        top = max(st, key=lambda e: float(e.get("created_at") or 0))
        return [s for s in main._stack_slots(top.get("label"), json.dumps(top.get("names") or []))
                if s.get("enabled") and s.get("criteria")]
    except Exception as e:
        print("view1 stack unreadable:", e)
        return []


def registry_metrics(s, tf):
    """strategy_registry.Metrics for one cell's stats (None when PFnet is undefined: no losing trade)."""
    import strategy_registry as sr
    if s is None or s.get("pfnet") is None:
        return None
    return sr.Metrics(pfnet=float(s["pfnet"]), pfgross=float(s["pfgross"]) if s.get("pfgross") is not None else float("nan"),
                      win_rate_pct=float(s["win_pct"]), n_trades=int(s["n"]), cost_drag_pct=100 * COST,
                      avg_held_hrs=float(s["avg_held_hrs"]), universe=UNIVERSE, run_ref=RUN_REF,
                      avg_held_bars=float(s["avg_held_bars"]), avg_held_raw_unit=f"{tf} bars")


def viability(tag, tf, s, slots):
    """(metrics_dict, registry_viable, view1_viable, view1_slot). Derived at read time; never stored in a registry."""
    import strategy_registry as sr
    m = registry_metrics(s, tf)
    if m is None:
        return None, None, False, None
    d = sr.StrategyDef(name=tag, asset_class=sr.AssetClass.FUTURES, categories=(sr.TradeCategory.COMMODITY,),
                       timeframe=tf, status=sr.StrategyStatus.RESEARCH, metrics=m, source=RUN_REF)
    reg = d.is_viable()
    epf = sr.effective_pfnet(d)
    v1, slot = False, None
    for sl in slots:
        cr = sl["criteria"]
        if not (cr["pf_min"] <= epf <= cr["pf_max"]):
            continue
        if (m.n_trades or 0) < cr["min_trades"]:
            continue
        mh = cr["max_hold_hrs"]
        if mh is not None and (m.avg_held_hrs is None or m.avg_held_hrs > mh):
            continue
        v1, slot = True, sl.get("name")
        break
    # universe / run_ref are the same for every cell: kept once in meta.registry_metrics_common (output size)
    md = {k: getattr(m, k) for k in ("pfnet", "pfgross", "win_rate_pct", "n_trades", "cost_drag_pct", "avg_held_hrs",
                                     "avg_held_bars", "avg_held_raw_unit")}
    if isinstance(md["pfgross"], float) and not math.isfinite(md["pfgross"]):
        md["pfgross"] = None
    return md, (None if reg is None else bool(reg)), v1, slot


# ------------------------------------------------------------------------------------------------ naming
def slug(s):
    s = re.sub(r"[^a-z0-9]+", "_", str(s).lower()).strip("_")
    return re.sub(r"_+", "_", s) or "x"


def ktag(k):
    return f"atr{k:.1f}".replace(".", "d")


def cell_tag(family, variant, sym, d, tf, k, mode):
    return f"{slug(family)}__{slug(variant)}_{sym}__{d}__{tf}__{ktag(k)}_{slug(mode)}__v1"


def pooled_key(family, variant, d, tf, k, mode):
    return f"{slug(family)}__{slug(variant)}_pool__{d}__{tf}__{ktag(k)}_{slug(mode)}__v1"


def variant_of_tag(tag):
    """Short variant slug from a live main.py tag: its 2nd segment + its params segment without the ATR part."""
    p = tag.split("__")
    if len(p) < 5:
        return slug(tag)[:40]
    par = "_".join(x for x in p[4].split("_") if not x.startswith("atr"))
    return slug(f"{p[1]}_{par}" if par else p[1])[:48]


def category(kind, d):
    if kind == "intraday":
        return "buy" if d == "long" else "short"
    if kind == "swing":
        return "swing" if d == "long" else "swing_short"
    return "multiday"


# ------------------------------------------------------------------------------------------------ signal adapters
def fired(res):
    """Truthiness of a main.py signal result: dict / True / (tag, sig) with a non-None signal."""
    if res is None or res is False:
        return False
    if isinstance(res, tuple):
        return any(x is not None and x is not False for x in res)
    if isinstance(res, (bool, np.bool_)):
        return bool(res)
    return bool(res)


def scan_last_bar(df, fn, window=320, warm=60):
    """Signal indices of a last-bar main.py function evaluated on df.iloc[i-window+1 : i+1] for every bar i. A function
    that raises on EVERY bar re-raises its first error (logged under `skipped`), never a silent zero-signal cell."""
    out, errs, first = [], 0, None
    n = len(df)
    for i in range(warm, n):
        try:
            if fired(fn(df.iloc[max(0, i - window + 1): i + 1])):
                out.append(i)
        except Exception as e:
            errs += 1
            first = first or e
    if first is not None and errs == max(0, n - warm):
        raise first
    return np.array(out, dtype=int)


class Fam:
    """One family. variants: [(variant_slug, long_spec, short_spec)], spec = ('bar', fn, window) | ('vec', fn) |
    ('flag', fn) | None; short_spec None = mirror of the long spec, 'none' = no short."""

    def __init__(self, name, kind, tfs, variants, note=""):
        self.name, self.kind, self.tfs, self.variants, self.note = name, kind, tuple(tfs), variants, note
        self._tfs = list(self.tfs)


def _bar(fn, window=320, warm=60):
    return ("bar", fn, window, warm)


def build_families(main, max_tags=DEFAULT_MAX_TAGS):
    fams, skipped = [], []

    def cap(seq):
        return list(seq)[:max_tags]

    def add(name, kind, tfs, variants, note=""):
        if variants:
            fams.append(Fam(name, kind, tfs, variants, note))
        else:
            skipped.append({"family": name, "reason": "no cells in main.py"})

    # 1. add_strategy_signal flag families (ORB, VWAP, MCX daily cells' rules ...): every tf. Params = main.backtest()
    #    defaults with open_min = 09:00 IST (MCX open) instead of 09:15.
    import inspect
    defaults = {k: v.default for k, v in inspect.signature(main.backtest).parameters.items()
                if v.default is not inspect.Parameter.empty and k not in ("symbol", "period", "interval", "strategy", "qty")}
    defaults["open_min"] = SESSION_OPEN_MIN
    src = inspect.getsource(main.add_strategy_signal)
    names = []
    for m_ in re.finditer(r'strategy (?:==|in) (\([^)]*\)|"[a-z0-9_]+")', src):
        names += re.findall(r'"([a-z0-9_]+)"', m_.group(1))
    for st in dict.fromkeys(names):
        def ff(df, _st=st):
            return main.add_strategy_signal(df, _st, dict(defaults))["long"].fillna(False).astype(bool).to_numpy()
        fams.append(Fam(st, "flag", TF_ORDER, [("rule", ("flag", ff), None)], "add_strategy_signal"))

    # 2. range / trend intraday engines (_auto_signal_core / short engine decision functions)
    def range_long(w):
        td = w[w.index.normalize() == w.index[-1].normalize()]
        return main._classify_market_regime(w, 9, 21, "ema") == "range" and main._vwap_mean_reversion_entry(td) is True

    def range_short(w):
        td = w[w.index.normalize() == w.index[-1].normalize()]
        return main._classify_market_regime(w, 9, 21, "ema") == "range" and main._vwap_mean_reversion_short_entry(td) is True

    def _trend(w, short):
        if main._classify_market_regime(w, 9, 21, "ema") != "trend":
            return False
        td = w[w.index.normalize() == w.index[-1].normalize()]
        cl = w["Close"].to_numpy(float)
        vol_ok, vavg = main._volume_confirms(w["Volume"].to_numpy(float))
        cv = float(w["Volume"].iloc[-1])
        vr = cv / vavg if vavg else None
        sf = main._moving_average(cl, 9, "ema") if len(cl) >= 9 else None
        ss = main._moving_average(cl, 21, "ema") if len(cl) >= 21 else None
        f = main._compute_universal_entry_score_short if short else main._compute_universal_entry_score
        return bool(f(w, td, vol_ok, sf, ss, None, 9, 21, "ema", vol_ratio=vr).get("entry_allowed"))

    add("range_engine", "intraday", ("5m", "15m"),
        [("vwap_mr", _bar(range_long, 400, 60), _bar(range_short, 400, 60))], "RANGE regime VWAP mean reversion")
    add("trend_engine", "intraday", ("5m", "15m"),
        [("universal_score", _bar(lambda w: _trend(w, False), 400, 60), _bar(lambda w: _trend(w, True), 400, 60))],
        "TREND regime 8-factor universal score")

    # 3. chan_kalman band intraday (CHAN_LONG_CELLS / CHAN_SHORT_CELLS): MCX masks (no NSE 15:15 cut: the sweep flattens)
    def chan_band_vec(df, tf, short, z, ve):
        n = len(df)
        ks = main.chan_kalman_series(df["Close"].to_numpy(float), ve)
        masks = (np.zeros(n, bool), np.zeros(n, bool), None)
        f = main.chan_kalman_band_short_entry_signal if short else main.chan_kalman_band_long_entry_signal
        out = []
        for i in range(30, n):
            a = max(0, i - 399)
            try:
                r = f(df.iloc[a:i + 1], tf, z=z, ve=ve, ks=(ks[0][a:i + 1], ks[1][a:i + 1]),
                      masks=(masks[0][a:i + 1], masks[1][a:i + 1], None))
            except Exception:
                continue
            if fired(r):
                out.append(i)
        return np.array(out, int)

    chan_keys = list(dict.fromkeys((ve, z) for _a, ve, z in getattr(main, "CHAN_LONG_CELLS", {}).values()))
    chan_vars = [(slug(f"band_z{z:g}_ve{ve:g}"),
                  ("vtf", lambda df, tf, _z=z, _ve=ve: chan_band_vec(df, tf, False, _z, _ve)),
                  ("vtf", lambda df, tf, _z=z, _ve=ve: chan_band_vec(df, tf, True, _z, _ve)))
                 for ve, z in chan_keys[:max_tags]]
    add("chan_kalman_band", "intraday", ("5m", "15m"), chan_vars)

    # 4. chan_gap (buy-on-gap / short-on-gap at the day's open, prior completed daily bars)
    def chan_gap_vec(df, tf, direction):
        """Signal at each IST day's first session bar: main.chan_gap_entry_signal(completed Yahoo daily bars dated
        before that day, that bar's open). Needs the 1d frame of the same symbol (CTX['daily'])."""
        daily = CTX.get("daily")
        if daily is None or not len(daily):
            raise ValueError("chan_gap needs the symbol's 1d frame (run with tf 1d available)")
        days = pd.DatetimeIndex(df.index).normalize()
        first = np.nonzero(np.r_[True, days[1:] != days[:-1]])[0]
        dix = pd.DatetimeIndex(daily.index).normalize()
        out = []
        for i in first:
            k = int(dix.searchsorted(days[i]))  # rows strictly before the session day
            if k < 100:
                continue
            try:
                if fired(main.chan_gap_entry_signal(daily.iloc[:k], float(df["Open"].iloc[i]), direction)):
                    out.append(int(i))
            except Exception:
                continue
        return np.array(out, int)

    add("chan_gap", "intraday", ("5m", "15m"),
        [("gap_open", ("vtf", lambda df, tf: chan_gap_vec(df, tf, "long")),
          ("vtf", lambda df, tf: chan_gap_vec(df, tf, "short")))])

    # 5. daily / bar swing families (last-bar ports). Short = own short rule where it exists, else mirror.
    def tagged(cells, fn, window=320):
        return [(variant_of_tag(t), _bar(lambda w, _t=t: fn(w, _t), window), None) for t in cap(cells)]

    def dedupe_by(cells, keyf):
        out, seen_ = [], set()
        for t in cells:
            kk = keyf(t)
            if kk not in seen_:
                seen_.add(kk); out.append(t)
        return out

    gf = getattr(main, "GAPFADE_CELLS", {})
    add("gapfade", "swing", ("1d",), tagged(dedupe_by(gf, lambda t: gf[t][:2]), main.gapfade_long_entry_signal))
    md = getattr(main, "MACDDIV_LONG_CELLS", {})
    add("macddiv", "multiday", ("1h",), tagged(dedupe_by(md, lambda t: md[t][0]), main.macddiv_long_cell_signal, 400))
    add("chan_shape", "swing", ("1d",), tagged(list(getattr(main, "CHAN_SHAPE_CELLS", {}))[:1], main.chan_shape_long_entry_signal))
    add("chan_kalman_1d", "swing", ("1d",), tagged(getattr(main, "CHAN_KALMAN_1D_CELLS", {}), main.chan_kalman_1d_long_entry_signal))
    add("chan_kalman_1h", "swing", ("1h",), tagged(getattr(main, "CHAN_KALMAN_1H_CELLS", {}), main.chan_kalman_1h_long_entry_signal, 400))
    mv = getattr(main, "MINERVINI_LAB_LIVE_CELLS", {})
    add("minervini_lab", "swing", ("1d",), tagged(dedupe_by(mv, lambda t: mv[t][:2]), main.minervini_lab_live_entry_signal))
    add("minervini_vcp", "swing", ("1d",), [("vcp_rsnone", _bar(lambda w: main.minervini_vcp_entry_signal(w, None)), None)])
    add("primary_base", "swing", ("1d",), [("base", _bar(main.primary_base_entry_signal), None)])
    add("power_play", "swing", ("1d",), [("power_play", _bar(main.power_play_entry_signal), None)])
    add("order_block", "swing", ("1d",), [("order_block", _bar(main.order_block_entry_signal), None)])
    add("volume_profile_poc", "swing", ("1d",), [("poc", _bar(main.volume_profile_poc_entry_signal), None)])
    bl = list(getattr(main, "BRK20_LONG_SWING_CELLS", ()))
    bs = {(a_, r_) for _t, a_, r_ in getattr(main, "BRK20_SHORT_SWING_CELLS", ())}
    add("brk20_min_rr", "swing", ("1d",),
        [(variant_of_tag(t), _bar(lambda w, _a=a_, _r=r_: main.brk20_min_rr_entry_signal(w, "long", _a, _r)),
          _bar(lambda w, _a=a_, _r=r_: main.brk20_min_rr_entry_signal(w, "short", _a, _r)) if (a_, r_) in bs else None)
         for t, a_, r_ in cap(bl)])
    add("brk20_1h", "swing", ("1h",), tagged(getattr(main, "BRK20_1H_LONG_CELLS", {}), main.brk20_1h_long_entry_signal, 400))
    il, ish = list(getattr(main, "ISLAND_SWING_TAGS", ())), list(getattr(main, "ISLAND_SHORT_TAGS", ()))
    add("island", "swing", ("1d",),
        [(variant_of_tag(t), _bar(lambda w, _t=t: main.island_swing_entry_signal(w, _t)),
          _bar(lambda w, _t=t.replace("__long__", "__short__"): main.island_short_entry_signal(w, _t))
          if t.replace("__long__", "__short__") in ish else None) for t in cap(il)])
    add("island_4h", "swing", ("4h",),
        [(variant_of_tag(t), _bar(lambda w, _t=t: main._island_long_4h_signal(w, _t)), None)
         for t in cap(dedupe_by([c[0] for c in getattr(main, "ISLAND_LONG_4H_CELLS", ())],
                                lambda t: dict((c[0], c[1]) for c in main.ISLAND_LONG_4H_CELLS)[t]))])
    add("island_1h", "swing", ("1h",),
        [(variant_of_tag(c[0]), _bar(lambda w, _t=c[0]: main._island_long_1h_signal(w, _t), 400), None)
         for c in cap(getattr(main, "ISLAND_LONG_1H_CELLS", ()))[:1]])
    td_ = list(getattr(main, "TRIDESC_ALL_TAGS", ()))
    tdl = [t for t in td_ if "__long__" in t]
    add("tri_desc", "swing", ("1d",),
        [(variant_of_tag(t), _bar(lambda w, _t=t: main.tri_desc_entry_signal(w, _t)),
          _bar(lambda w, _t=t.replace("__long__", "__short__"): main.tri_desc_entry_signal(w, _t))
          if t.replace("__long__", "__short__") in td_ else None)
         for t in cap(dedupe_by(tdl, lambda t: t.split("__")[4].split("_", 1)[-1]))])
    add("swingminrr", "swing", ("1d",),
        tagged(dedupe_by(list(getattr(main, "SWINGMINRR_TAGS", ())), lambda t: t.split("__")[4].split("_", 1)[-1]),
               lambda w, t: main.swingminrr_vcp_entry_signal(w, t, None)))
    add("swingminrr_gate", "swing", ("1h",),
        [("brk20_gate", _bar(lambda w: main.brk20_min_rr_entry_signal(
            w, "long", main.SWINGMINRR_GATE_SHORT_1H_ATR, main.SWINGMINRR_GATE_SHORT_1H_RR), 400),
          _bar(main.swingminrr_gate_short_entry_signal, 400))])
    pl, pls = getattr(main, "PL1D_CELLS", {}), getattr(main, "PL1D_SHORT_CELLS", {})
    add("pl1d", "swing", ("1d",),
        [(variant_of_tag(t), _bar(lambda w, _t=t: main.pl1d_long_entry_signal(w, _t)),
          _bar(lambda w, _t=t.replace("__long__", "__short__"): main.pl1d_short_entry_signal(w, _t))
          if t.replace("__long__", "__short__") in pls else None) for t in cap(pl)])
    p4 = getattr(main, "PL1D_LONG_4H_CELLS", {})
    add("pl1d_4h", "swing", ("4h",),
        [(variant_of_tag(t), _bar(lambda w, _t=t: main._pl1d_long_4h_signal(w, _t)), None)
         for t in cap(dedupe_by(p4, lambda t: p4[t][0]))])
    add("cup_cheat", "swing", ("1h",), tagged(list(getattr(main, "CUP_CHEAT_1H_CELLS", {}))[:1], main.cup_cheat_3c_entry_signal, 400))
    ev = getattr(main, "ENVELOPE_1H_CELLS", {})
    evl = [t for t in ev if ev[t][0] == "long"]
    evs = [t for t in ev if ev[t][0] == "short"]
    add("envelope", "swing", ("1h",),
        [("fade", _bar(lambda w, _t=evl[0]: main.envelope_fade_entry_signal(w, _t), 400),
          _bar(lambda w, _t=evs[0]: main.envelope_fade_entry_signal(w, _t), 400) if evs else None)] if evl else [])
    eb = list(getattr(main, "ELDER_B3_ALL_TAGS", ()))
    ebl = dedupe_by([t for t in eb if "__long__" in t], lambda t: (t.split("__")[1], t.split("__")[4].split("_", 1)[-1]))
    add("elder_b3", "swing", ("1d",),
        [(variant_of_tag(t), _bar(lambda w, _t=t: main.elder_b3_entry_signal(w, _t)),
          _bar(lambda w, _t=t.replace("__long__", "__short__"): main.elder_b3_entry_signal(w, _t))
          if t.replace("__long__", "__short__") in eb else None) for t in cap(ebl)])
    add("gap_and_go", "swing", ("1d",),
        [("swing", _bar(main.gap_and_go_entry_signal), _bar(main.gap_and_go_entry_signal_short))])
    gx = getattr(main, "GAP_AND_GO_EXITFAMILY_CELLS", {})
    add("gap_and_go_exitfamily", "multiday", ("1d",),
        [("exitfamily", _bar(main.gap_and_go_exitfamily_entry_signal), None)] if gx else [])
    add("tasuki_short", "swing", ("1d",),
        [("gap", ("mirror_of_short",), _bar(main.tasuki_short_signal))] if getattr(main, "TASUKI_SHORT_CELLS", None) else [])
    for fam_ in list(getattr(main, "ONEIL_FAMILIES", ())) + list(getattr(main, "ONEIL_PATTERN_FAMILIES", ())):
        add(fam_, "multiday", ("1d",),
            [("rsnone", _bar(lambda w, _f=fam_: main.oneil_entry_signal(w, "1d", _f, "long"), 320, 260),
              _bar(lambda w, _f=fam_: main.oneil_entry_signal(w, "1d", _f, "short"), 320, 260))])

    # 6. pattern-lab live cells (docs/pattern_live_cells.json): scripts/pattern_lab.py rule arrays via main._pattern_lab
    def pattern_vec(df, rule):
        pl_ = main._pattern_lab()
        d = pl_.clean_bars(df[["Open", "High", "Low", "Close", "Volume"]].dropna())
        sigs = pl_.all_signals(d)
        sigs = {**sigs, **{kk.replace("__", "_"): vv for kk, vv in sigs.items()}}
        if "&" in rule:
            a_, b_ = rule.split("&")
            if a_ not in sigs or b_ not in sigs:
                return np.array([], int)
            A, B = np.asarray(sigs[a_][0], bool), np.asarray(sigs[b_][0], bool)
            Bn = pl_.near_helper(B) if hasattr(pl_, "near_helper") else (
                pd.Series(B).rolling(3, min_periods=1).max().astype(bool).to_numpy())
            arr = A & Bn
        elif rule in sigs:
            arr = np.asarray(sigs[rule][0], bool)
        else:
            return np.array([], int)
        pos = np.nonzero(arr)[0]
        return np.array([df.index.get_loc(d.index[p]) for p in pos if d.index[p] in df.index], int)

    rules = list(dict.fromkeys(c[1] for c in getattr(main, "_PATTERN_LIVE_CELLS", ())))
    add("pattern", "swing", ("1d",),
        [(slug(r_.replace("&", "_x_")), ("vtf", lambda df, tf, _r=r_: pattern_vec(df, _r)), None) for r_ in cap(rules)])

    # 7. books 7-12 (BOOK_DAILY_CELLS / BOOK_BARS_CELLS): main._book_precompute whole-series sig (+1 long, -1 short)
    def book_vec(df, cell, want, tf):
        frame = df[["Open", "High", "Low", "Close", "Volume"]].copy()
        pre = main._book_precompute(frame, tuple(cell[:4]) + (tf,) + tuple(cell[5:]))  # the frame's own tf
        sig = np.asarray(pre["sig"], int)
        return np.nonzero(sig == want)[0]

    book_groups = {}
    for cells in (getattr(main, "BOOK_DAILY_CELLS", {}), getattr(main, "BOOK_BARS_CELLS", {})):
        for t, cell in cells.items():
            mod, fam_, var, _d, tf, pval = cell[:6]
            if fam_ in getattr(mod, "BENCH_FAMILIES", ("ltcm_relval",)):
                skipped.append({"family": f"book_{fam_}", "reason": NSE_ONLY_SKIPS["book_bench_families"]})
                continue
            g = book_groups.setdefault(fam_, {"tfs": [], "v": {}})
            if tf not in g["tfs"]:
                g["tfs"].append(tf)
            g["v"].setdefault((var, pval), cell)
    for fam_, g in book_groups.items():
        add(f"book_{fam_}", "swing", tuple(g["tfs"]),
            [(slug(f"{var}_{pval}"), ("vtf", lambda df, tf, _c=cell: book_vec(df, _c, 1, tf)),
              ("vtf", lambda df, tf, _c=cell: book_vec(df, _c, -1, tf))) for (var, pval), cell in cap(g["v"].items())])

    for k_, why in NSE_ONLY_SKIPS.items():
        skipped.append({"family": k_, "reason": why})
    # dedupe skipped
    skipped = [dict(t) for t in {tuple(sorted(x.items())) for x in skipped}]
    return fams, skipped


def family_tfs(fam, all_tfs=False):
    """Flag families: every tf. Intraday families: their native tfs. Others: native + DEFAULT_EXTRA_TFS (or all)."""
    if all_tfs or fam.kind == "flag":
        return list(TF_ORDER) if (fam.kind != "intraday") else [t for t in TF_ORDER if t in INTRADAY_TFS]
    out = list(fam.tfs)
    if fam.kind != "intraday":
        for t in fam.tfs:
            out += [x for x in DEFAULT_EXTRA_TFS.get(t, ()) if x not in out]
    return [t for t in TF_ORDER if t in out]


def signal_indices(spec, df, tf):
    kind = spec[0]
    if kind == "flag":
        flag = spec[1](df)
        prev = np.r_[False, flag[:-1]]
        return np.nonzero(flag & ~prev)[0], flag
    if kind == "vtf":
        return np.asarray(spec[1](df, tf), int), None
    if kind == "bar":
        return scan_last_bar(df, spec[1], spec[2], spec[3]), None
    raise ValueError(kind)


def run_cells(fam, variant, spec, df, tf, sym, d, slots, cells):
    """Signal once, then the 50-cell exit grid. Returns the number of cells written."""
    sig, flag = signal_indices(spec, df, tf)
    if not len(sig):
        return 0, sig
    o, h, l, c = (df[x].to_numpy(float) for x in ("Open", "High", "Low", "Close"))
    a = atr14(df)
    intraday = tf in INTRADAY_TFS and (SAME_DAY_ALL or fam.kind in ("intraday", "flag"))
    flat_i = entry_ok = day = None
    if intraday:
        flat_i, entry_ok = intraday_bounds(df.index, tf)
        # 1d (same-day mode only): the signal is a day close, the entry the next open, so no same-day check
        day = None if tf == "1d" else pd.DatetimeIndex(df.index).normalize().asi8
    cat = category("intraday" if intraday else ("swing" if fam.kind == "flag" else fam.kind), d)
    wrote = 0
    for k in KS:
        for mode in MODES:
            tr = simulate(o, h, l, c, a, sig, k, mode, max_hold=None if intraday else MAX_HOLD[tf],
                          flat_i=flat_i, entry_ok=entry_ok, rule=flag, day=day)
            s = stats(tr, tf)
            if s is None:
                continue
            tag = cell_tag(fam.name, variant, sym, d, tf, k, mode)
            md, reg, v1, slot = viability(tag, tf, s, slots)
            cells[tag] = {**s, "family": fam.name, "variant": slug(variant), "symbol": SYMS.get(sym, sym), "sym": sym,
                          "dir": d, "tf": tf, "category": cat, "atr_k": k, "exit": mode,
                          "pooled_key": pooled_key(fam.name, variant, d, tf, k, mode),
                          "registry_metrics": md, "registry_viable": reg, "view1_viable": v1, "view1_slot": slot}
            wrote += 1
    return wrote, sig


def shrunk_pfnet(sum_win, sum_loss, n, prior_n=None):
    """B-2044 report-only: pooled PFnet with prior_n pseudo-trades of the sample's mean |net return|, half won and half
    lost, so a small sample is pulled toward 1.00 and a 'no losses' sample gets a finite value. Never a wiring input."""
    pn = SHRINK_PRIOR_N if prior_n is None else prior_n
    if not n:
        return None
    a = pn * ((sum_win + sum_loss) / n) / 2
    return round((sum_win + a) / (sum_loss + a), 3) if (sum_loss + a) > 0 else None


def pool(cells):
    """Pooled PFnet per pooled_key across symbols (sum of winning / losing net returns, strict > 1.00 flag)."""
    agg = {}
    for t, s in cells.items():
        g = agg.setdefault(s["pooled_key"], {"sum_win": 0.0, "sum_loss": 0.0, "n": 0, "syms": [], "family": s["family"],
                                             "tf": s["tf"], "dir": s["dir"], "category": s["category"]})
        g["sum_win"] += s["sum_win"]; g["sum_loss"] += s["sum_loss"]; g["n"] += s["n"]; g["syms"].append(s["sym"])
    for g in agg.values():
        g["pfnet"] = round(g["sum_win"] / g["sum_loss"], 3) if g["sum_loss"] > 0 else None
        g["no_losses"] = g["sum_loss"] == 0 and g["n"] > 0  # B-2044: "n trades, no losses", not a real PFnet
        g["pfnet_shrunk"] = shrunk_pfnet(g["sum_win"], g["sum_loss"], g["n"])  # B-2044 report-only
        g["gt1"] = bool(g["pfnet"] is not None and g["pfnet"] > 1.0) or (g["sum_loss"] == 0 and g["sum_win"] > 0)
        g["sum_win"], g["sum_loss"] = round(g["sum_win"], 4), round(g["sum_loss"], 4)
    for s in cells.values():
        g = agg[s["pooled_key"]]
        s["pooled_pfnet"], s["pooled_gt1"] = g["pfnet"], g["gt1"]
    return agg


def summarize(cells):
    out = {"cells": len(cells), "pfnet_gt1": 0, "pooled_gt1": 0, "registry_viable": 0, "view1_viable": 0,
           "by_category": {}}
    for s in cells.values():
        b = out["by_category"].setdefault(s["category"], {"cells": 0, "pfnet_gt1": 0, "pooled_gt1": 0,
                                                          "registry_viable": 0, "view1_viable": 0})
        flags = {"cells": True, "pfnet_gt1": s["pfnet"] is not None and s["pfnet"] > 1.0, "pooled_gt1": s["pooled_gt1"],
                 "registry_viable": s["registry_viable"] is True, "view1_viable": s["view1_viable"] is True}
        for kk, v in flags.items():
            if v:
                b[kk] += 1
                if kk != "cells":
                    out[kk] += 1
    return out


def run_sweep(frames, fams, slots, budget_s=None, skipped=None, log=print):
    """frames: {(sym, tf): df}. Returns (cells, skipped)."""
    t0 = time.time()
    cells, skipped = {}, list(skipped or [])
    for fam in fams:
        for (sym, tf), df in frames.items():
            if tf not in fam._tfs:
                continue
            if budget_s is not None and time.time() - t0 > budget_s:
                skipped.append({"family": fam.name, "sym": sym, "tf": tf, "reason": "time budget reached"})
                continue
            mdf = mirror(df)
            CTX["daily"] = frames.get((sym, "1d"))
            for variant, lspec, sspec in fam.variants:
                for d in ("long", "short"):
                    try:
                        if d == "long" and lspec == ("mirror_of_short",):
                            # long = the family's own short rule run on the mirror series, traded on the real series
                            sig, _ = signal_indices(sspec, mdf, tf)
                            spec, src = ("vtf", lambda _df, _tf, _s=sig: _s), df
                        elif d == "long":
                            spec, src = lspec, df
                        elif sspec is None:  # short = the long rule on the mirror series (template convention)
                            spec, src = lspec, mdf
                        else:  # own short rule: signal on the real series, traded on the mirror (short P&L)
                            sig, _ = signal_indices(sspec, df, tf)
                            spec, src = ("vtf", lambda _df, _tf, _s=sig: _s), mdf
                        run_cells(fam, variant, spec, src, tf, sym, d, slots, cells)
                    except Exception as e:
                        skipped.append({"family": fam.name, "variant": variant, "sym": sym, "tf": tf, "dir": d,
                                        "reason": f"error: {type(e).__name__}: {e}"[:200]})
        if not any(c["family"] == fam.name for c in cells.values()):
            skipped.append({"family": fam.name, "reason": "ran, but no entry signal (or no closed trade) on any symbol/tf"})
        log(f"done {fam.name} cells={len(cells)} t={time.time() - t0:.0f}s")
    return cells, skipped


def main_run(argv=None):
    global COST
    ap = argparse.ArgumentParser()
    ap.add_argument("--family", default="", help="comma-separated family names or prefixes (matrix split)")
    ap.add_argument("--sym", default="", help="comma-separated symbol codes: gc,si,cl,ng")
    ap.add_argument("--tf", default="", help="comma-separated timeframes")
    ap.add_argument("--all-tfs", action="store_true", help="run every family on all five timeframes")
    ap.add_argument("--max-tags", type=int, default=DEFAULT_MAX_TAGS)
    ap.add_argument("--budget-min", type=float, default=280.0)
    ap.add_argument("--out", default="docs/mcx_category_sweep_results.json")
    a = ap.parse_args(argv)
    import main
    COST = main.ROUND_TRIP_COST_PCT / 100
    fams, skipped = build_families(main, a.max_tags)
    if a.family:
        want = [x.strip() for x in a.family.split(",") if x.strip()]
        fams = [f for f in fams if any(f.name == w or f.name.startswith(w) for w in want)]
    syms = [s for s in (a.sym.split(",") if a.sym else SYMS) if s in SYMS]
    pool_only = [s for s in (a.sym.split(",") if a.sym else POOL_ONLY_SYMS) if s in POOL_ONLY_SYMS]  # B-2044
    all_syms = {**POOL_ONLY_SYMS, **SYMS}
    tfw = set(a.tf.split(",")) if a.tf else set(TF_ORDER)
    for f in fams:
        f._tfs = [t for t in family_tfs(f, a.all_tfs) if t in tfw]
    need = {t for f in fams for t in f._tfs}
    if any(f.name == "chan_gap" and f._tfs for f in fams):
        need.add("1d")  # chan_gap reads the symbol's daily history
    for k_, s_ in DROPPED_SYMS.items():
        skipped.append({"sym": k_, "symbol": s_, "reason": "out of scope (user 2026-12-15: gold, silver, crude, natural gas only)"})
    frames = {}
    for sk in syms + pool_only:
        for tf in TF_ORDER:
            if tf not in need:
                continue
            try:
                df = fetch(all_syms[sk], tf)
            except Exception as e:
                skipped.append({"sym": sk, "tf": tf, "reason": f"fetch failed: {e}"[:200]}); continue
            if len(df) < MIN_BARS:
                skipped.append({"sym": sk, "tf": tf, "reason": f"no data / too short ({len(df)} bars)"}); continue
            frames[(sk, tf)] = df
            print("fetched", sk, tf, len(df), flush=True)
    slots = load_view1_slots()
    cells, skipped = run_sweep(frames, fams, slots, a.budget_min * 60, skipped, log=lambda m: print(m, flush=True))
    pooled = pool(cells)
    # B-2044: pool-only (Brent) cells stay in `cells` so mcx_cell_holds.py pools their holds too; gen_mcx_intraday_cells.py
    # wires only gold/silver/crude/gas rows, and the summary counts only those.
    summary = summarize({t: c for t, c in cells.items() if c.get("sym") not in POOL_ONLY_SYMS})
    out = {"meta": {"cost_pct": 100 * COST, "symbols": {k: SYMS[k] for k in syms},
                    "pool_only_symbols": {k: POOL_ONLY_SYMS[k] for k in pool_only}, "shrink_prior_n": SHRINK_PRIOR_N,
                    "daily_period": TFS["1d"][1], "recorded_bars": "docs/intraday/proxy (merged on 5m/15m/1h)",
                    "ks": KS, "modes": MODES,
                    "max_tags": a.max_tags, "max_hold_bars": MAX_HOLD, "session_ist": "09:00-23:30",
                    "intraday_flatten_ist": "23:00", "entry_cutoff_ist": "22:30",
                    "families": {f.name: {"kind": f.kind, "tfs": f._tfs, "variants": [v[0] for v in f.variants]} for f in fams},
                    "view1_slots": [s.get("criteria") | {"name": s.get("name")} for s in slots],
                    "registry_metrics_common": {"universe": UNIVERSE, "run_ref": RUN_REF,
                                                "asset_class": "futures", "category": "commodity"},
                    "generated_utc": pd.Timestamp.utcnow().isoformat()},
           "summary": summary, "cells": cells, "pooled": pooled, "skipped": skipped}
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(out, f, separators=(",", ":"), default=lambda x: None if isinstance(x, float) and not math.isfinite(x) else str(x))
    print(json.dumps(summary))
    top = sorted((s for s in pooled.items() if s[1]["pfnet"] and s[1]["gt1"] and s[1]["n"] >= 30),
                 key=lambda kv: -kv[1]["pfnet"])[:15]
    for k_, g in top:
        print(k_, g["pfnet"], g["n"])
    return out


if __name__ == "__main__":
    main_run()
