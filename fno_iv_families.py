"""B-2076..B-2081 (user 2026-12-21 / 12-22): the IV / VIX families of scripts/b2075_iv_families.py as PAPER variants.

Pure logic (no DB, no network, no orders). fno_iv_paper.py holds the glue. Same trigger, stop and exit rules as the research:
  signal   first opening-range break or first EMA9x21 cross of the day on COMPLETED NIFTY / SENSEX bars, one per day;
  stop     entry-bar close -/+ k x ATR14 (mean true range) of the index; exits on the index (R target, breakeven,
           ATR trail armed at 1R, or 15:10 IST);
  gate     PRIOR-day India VIX close (and its change on the prior day): never today's VIX, so no look-ahead.
Selection (docs/backtest_data/b2075_iv_families_20261221.json): n >= 30, PFnet > 1, OOS PFnet > 1, best ret_per_day_pct, one
cell per trigger + timeframe + structure. The research premiums are a Black-Scholes proxy; these variants use real quotes.
"""
from __future__ import annotations

import datetime as dt

SYMS = {"NIFTY": "^NSEI", "SENSEX": "^BSESN"}
TF_MIN = {"5m": 5, "15m": 15, "1h": 60}
OPEN_MIN, FLAT_MIN = 9 * 60 + 15, 15 * 60 + 10
FRESH_MIN = 12  # a signal bar older than this is not entered (bars reach the bot 2-3 min after they close)
ENGINE = "index_iv"  # src_engine of the View 8 / 9 rows


def _v(view, tag, trig, tf, gate, k, ex, cut=(14, 45), **kw):
    return dict({"tag": tag, "view": view, "trig": trig, "tf": tf, "gate": gate, "k": k, "ex": ex, "cut": cut}, **kw)


V7_DEBIT = (
    _v(7, "trend_debit__orb_none_w2__long_opt__5m__atr2d5_r2__v1", "orb", "5m", "none", 2.5, "r2", width=2),
    _v(7, "trend_debit__orb_none_w2__long_opt__15m__atr1d5_atrtrail__v1", "orb", "15m", "none", 1.5, "atrtrail", width=2),
    _v(7, "trend_debit__orb_vixlt15_w4__long_opt__5m__atr2d5_atrtrail__v1", "orb", "5m", "vixlt15", 2.5, "atrtrail", width=4),
    _v(7, "trend_debit__orb_none_w4__long_opt__15m__atr4d0_r1__v1", "orb", "15m", "none", 4.0, "r1", width=4),
    _v(7, "trend_debit__ema_vixlt15_w2__long_opt__5m__atr4d0_r2__v1", "ema", "5m", "vixlt15", 4.0, "r2", width=2),
    _v(7, "trend_debit__ema_vixlt15_w4__long_opt__5m__atr4d0_r2__v1", "ema", "5m", "vixlt15", 4.0, "r2", width=4),
)
V7_CONDOR = tuple(  # sold on expiry day (dte0) or the session before (dte1) at 10:15 IST, wings 4 strikes out
    dict(tag=f"expiry_condor__{code}_dte{dte}_none__short_opt__1h__w4_{ex}__v1", view=7, trig="expiry", tf="1h", gate="none",
         off=off, dte=dte, ex=ex)
    for code, off, dte, ex in (("c0d5", 0.005, 0, "tp50_sl1x"), ("fly", 0.0, 0, "hold"), ("c1d0", 0.01, 0, "sl1x"),
                               ("c1d0", 0.01, 1, "sl1x")))
V8 = (
    _v(8, "fut_vixdiv__orb_vixdiv__both__5m__atr4d0_be0d5__v1", "orb", "5m", "vixdiv", 4.0, "be0d5", hedge=None),
    _v(8, "fut_vixdiv__orb_vixdiv__both__15m__atr1d5_r3__v1", "orb", "15m", "vixdiv", 1.5, "r3", hedge=None),
    _v(8, "fut_vixdiv__ema_vixdiv__both__15m__atr1d5_atrtrail__v1", "ema", "15m", "vixdiv", 1.5, "atrtrail", hedge=None),
    _v(8, "fut_vixdiv__ema_vixdiv__both__5m__atr2d5_be0d5__v1", "ema", "5m", "vixdiv", 2.5, "be0d5", hedge=None),
)
V9 = (  # collar cells need a sold leg View 9 does not have: only the single bought 25-delta hedge is wired
    _v(9, "fut_hedge_iv__ema_vixdiv_d25__both__15m__atr1d5_r2__v1", "ema", "15m", "vixdiv", 1.5, "r2", hedge="d25"),
    _v(9, "fut_hedge_iv__orb_vixdiv_d25__both__15m__atr2d5_r1d5__v1", "orb", "15m", "vixdiv", 2.5, "r1d5", hedge="d25"),
)
# View 6: bought ATM option (CE up, PE down), parked to paper. `trail` 0.40 is the premium SL View 6 needs: 40% under the
# entry, trailing 40% under the peak once the premium is up 40%. The research had no premium stop (index stop / target only).
V6_TRAIL = 0.40
V6 = (
    _v(6, "ivrv_gamma__orb_vixlt15_c1330__long_opt__5m__atr2d5_r2__v1", "orb", "5m", "vixlt15", 2.5, "r2", cut=(13, 30)),
    _v(6, "ivrv_gamma__orb_vixlt15_c1445__long_opt__15m__atr2d5_r1d5__v1", "orb", "15m", "vixlt15", 2.5, "r1d5"),
    _v(6, "ivrv_gamma__ema_vixlt15_c1445__long_opt__5m__atr4d0_r2__v1", "ema", "5m", "vixlt15", 4.0, "r2"),
    _v(6, "ivrv_gamma__ema_vixlt15_c1330__long_opt__1h__atr1d0_close__v1", "ema", "1h", "vixlt15", 1.0, "close", cut=(13, 30)),
)
# B-2316 / B-2317 (daily discovery, 31-Dec-2026): the first session after a market holiday, NIFTY put spread and put
V7_EVENT = (_v(7, "trend_debit__postholiday_none_w5__long_opt__15m__atr4d0_close__v1", "postholiday", "15m", "none", 4.0, "close", width=5, syms=("NIFTY",)),)
V6_EVENT = (_v(6, "ivrv_gamma__postholiday_none_c0945__long_opt__15m__atr4d0_close__v1", "postholiday", "15m", "none", 4.0, "close", syms=("NIFTY",)),)

# B-2345 / B-2346 (daily discovery, 1-Jan-2027): the session after a sector shock (oi_washout.shock_lists), NIFTY call spread and call. PAPER ONLY
V7_SHOCK = (_v(7, "trend_debit__secshock_none_w5__long_opt__15m__atr4d0_close__v1", "secshock", "15m", "none", 4.0, "close", width=5, syms=("NIFTY",)),)
V6_SHOCK = (_v(6, "ivrv_gamma__secshock_none_c0945__long_opt__15m__atr4d0_close__v1", "secshock", "15m", "none", 4.0, "close", syms=("NIFTY",)),)


def v7_variants() -> tuple:
    """The View 7 cells in fno_multileg.VARIANTS form. `iv` marks them: entries come from fno_iv_paper, not View 6."""
    base = {"trail": None, "target": None, "hold_min": 375}  # no time exit: index rule or 15:10 IST
    out = [dict(base, tag=v["tag"], structure="tdebit", k=v["width"], exit=f"atr{v['k']}_{v['ex']}", iv=v) for v in V7_DEBIT + V7_EVENT + V7_SHOCK]
    for v in V7_CONDOR:
        out.append(dict(base, tag=v["tag"], structure="condor", k=4, exit=v["ex"], iv=v,
                        profit_frac=0.5 if "tp50" in v["ex"] else None, loss_frac=1.0 if "sl1x" in v["ex"] else None))
    return tuple(out)


def _ema(vals, n):
    a, out, v = 2.0 / (n + 1), [], None
    for x in vals:
        v = x if v is None else v + a * (x - v)
        out.append(v)
    return out


def atr14(rows, i) -> float:
    """Mean true range of the 14 bars ending at rows[i] (the research's atr14)."""
    trs = []
    for j in range(max(0, i - 13), i + 1):
        _, _, h, l, _ = rows[j]
        p = rows[j - 1][4] if j else None
        trs.append(h - l if p is None else max(h - l, abs(h - p), abs(l - p)))
    return sum(trs) / len(trs)


def to_1h(rows15) -> list:
    """Hourly bars on the 09:15 grid from 15m bars; the last hour is kept only when complete."""
    out = []
    for ts, o, h, l, c in rows15:
        m = ts.hour * 60 + ts.minute - OPEN_MIN
        st = ts - dt.timedelta(minutes=m % 60)
        if out and out[-1][0] == st:
            b = out[-1]
            out[-1] = (st, b[1], max(b[2], h), min(b[3], l), c)
        else:
            out.append((st, o, h, l, c))
    if rows15:
        last_end = rows15[-1][0] + dt.timedelta(minutes=15)
        end = min(out[-1][0] + dt.timedelta(minutes=60), out[-1][0].replace(hour=15, minute=30))
        if last_end < end:
            out.pop()
    return out


def _end(rows, i, tf):
    return rows[i][0] + dt.timedelta(minutes=TF_MIN[tf])


def day_signal(rows, tf: str, trig: str, cut=(14, 45)):
    """(side, index of the signal bar) for the last day in `rows` (completed bars only), or None. As in the research, a
    signal with no full bar left before 15:10 IST (a 1h bar ending 14:15) is no trade."""
    got = _first_signal(rows, tf, trig, cut)
    if got and (_end(rows, got[1], tf) + dt.timedelta(minutes=TF_MIN[tf])).time() > dt.time(15, 10):
        return None
    return got


EVENT_SIDE = {"postholiday": -1, "secshock": 1}   # bought puts / calls from the first completed bar on, when the caller says the event is there


def first_bar_signal(rows, side):
    """(side, index of today's first bar), or None when the 09:15 bar is missing."""
    i = next((i for i, r in enumerate(rows) if r[0].date() == rows[-1][0].date()), None)
    return (side, i) if i is not None and rows[i][0].time() == dt.time(9, 15) else None


def _first_signal(rows, tf, trig, cut):
    if not rows:
        return None
    day = rows[-1][0].date()
    first = len(rows) - 1
    while first > 0 and rows[first - 1][0].date() == day:
        first -= 1
    if rows[first][0].time() != dt.time(9, 15):
        return None
    or_end = dt.time(9, 45) if TF_MIN[tf] < 60 else dt.time(10, 15)
    pre = [i for i in range(first, len(rows)) if _end(rows, i, tf).time() <= or_end]
    if not pre or _end(rows, pre[-1], tf).time() != or_end:
        return None  # the opening range is not complete yet
    live = [i for i in range(pre[-1] + 1, len(rows)) if _end(rows, i, tf).time() <= dt.time(*cut)]
    if trig == "orb":
        hi, lo = max(rows[i][2] for i in pre), min(rows[i][3] for i in pre)
        return next(((1 if rows[i][4] > hi else -1, i) for i in live if rows[i][4] > hi or rows[i][4] < lo), None)
    closes = [r[4] for r in rows]
    f, s = _ema(closes, 9), _ema(closes, 21)
    for i in live:
        if f[i - 1] <= s[i - 1] and f[i] > s[i]:
            return 1, i
        if f[i - 1] >= s[i - 1] and f[i] < s[i]:
            return -1, i
    return None


def index_exit(rows, entry_start, side: int, k: float, ex: str, live=None, c0=None, risk=None):
    """Research under_exit on the bars after the entry bar, then the stop / target at the live index price.
    (reason, index level) or None while the trade stays open. c0 / risk: the entry values, used when stored."""
    e = next((i for i in range(len(rows) - 1, -1, -1) if rows[i][0] == entry_start), None)
    if c0 is None or risk is None:
        if e is None:
            return None
        c0, risk = rows[e][4], k * atr14(rows, e)
    stop = c0 - side * risk
    mult = {"r1": 1.0, "r1d5": 1.5, "r2": 2.0, "r3": 3.0}.get(ex)
    tgt = c0 + side * mult * risk if mult else None
    best, be_done = c0, False
    for _, _, h, l, c in (rows[e + 1:] if e is not None else ()):
        if ((l if side > 0 else h) - stop) * side <= 0:
            return "index_stop", stop
        fav = h if side > 0 else l
        if tgt is not None and (fav - tgt) * side >= 0:
            return "index_target", tgt
        best = max(best, c) if side > 0 else min(best, c)
        if ex in ("be0d5", "be1") and not be_done and (fav - (c0 + side * (0.5 if ex == "be0d5" else 1.0) * risk)) * side >= 0:
            stop, be_done = c0, True
        if ex == "atrtrail" and (best - (c0 + side * risk)) * side >= 0:
            stop = max(stop, best - risk) if side > 0 else min(stop, best + risk)
    if live:
        if (live - stop) * side <= 0:
            return "index_stop", live
        if tgt is not None and (live - tgt) * side >= 0:
            return "index_target", live
    return None


def gate_skip(gate: str, side: int, vix):
    """None = enter. vix = (prior-day close, its change vs the day before or None) or None."""
    if gate == "none":
        return None
    if not vix or vix[0] is None or (gate == "vixdiv" and vix[1] is None):
        return "skipped_vix_missing"
    if gate == "vixlt15":
        return None if vix[0] < 15.0 else "skipped_vix_not_below_15"
    if gate == "vixdiv":
        return None if (vix[1] < 0 if side > 0 else vix[1] > 0) else "skipped_vix_not_diverging"
    return "skipped_unknown_gate"


def nearest(strikes, x):
    return min(strikes, key=lambda s: abs(s - x)) if strikes else None


def condor_pairs(strikes, spot: float, off: float, wing: int = 4):
    """[(strike or None, right, side)] of the short condor / fly: shorts `off` x spot away from the ATM, wings beyond."""
    s = sorted(strikes)
    if len(s) < 2:
        return []
    step = min(b - a for a, b in zip(s, s[1:]))
    atm, n = nearest(s, spot), max(round(spot * off / step), 0)

    def at(j):
        return next((x for x in s if abs(x - (atm + j * step)) < 1e-6), None)
    return [(at(n), "CE", -1), (at(-n), "PE", -1), (at(n + wing), "CE", 1), (at(-n - wing), "PE", 1)]
