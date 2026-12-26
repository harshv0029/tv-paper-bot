#!/usr/bin/env python3
"""Four book rules that had no harness (B-536, B-538, B-604, B-605). Research only, no main.py edits.

exits    base entries of douglas_trade_mgmt_research (EMA13 dip, 20-bar breakout). Exit variants, stop on every trade:
  hold            stop + 30-bar limit only (control)
  trail           + trailing stop 3 x ATR from the best close (control for the exhaustion rules)
  trail_rsi       trail + RSI14 back under 70 after being over it            (B-538 exhaustion by rule)
  trail_roc       trail + ROC10 turns negative after being positive
  trail_climax    trail + up bar with volume > 3 x the 20-bar average and range > 2 x ATR
  trail_channel   trail + close beyond the 60-bar regression line + 2 deviations in the trade's direction   (B-505 upper channel line)
  struct          stop + exit when the last confirmed swing high AND swing low are both under the ones before (B-536)
regime   (B-604, Elder) ADX14 > 25 at the signal = trend, else range. flat = same size, 2 x ATR stop everywhere; elder = trend
  half size with a 3 x ATR stop, range full size with a 1.5 x ATR stop; anti = the reverse. A trade's return is multiplied by its size.
scalein  (B-605, Elder) a trading range = 20-bar range not wider than 5 x ATR. third1 = 1/3 when the close is in the top quarter of
  the range, 1/3 at the breakout, 1/3 at a pullback to the old high + dip x ATR within 10 bars; allin = everything at the breakout,
  inside the same kind of range. One stop for all parts, ATR multiple under the first fill; 30-bar limit. Return on the full size.
Both directions (the short side is the exact mirror), ATR 1.5 / 2 / 3, 0.8% round trip on every part, one position per stock.
    python3 scripts/run_on_store.py run book_exit_ideas_research.py --family exits --interval 1d --shard 0 --nshards 1 --out out"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import elder_indicators_research as er  # noqa: E402
import elder_lab_driver as drv  # noqa: E402
from douglas_trade_mgmt_research import BASES  # noqa: E402

FAMILIES = ("exits", "regime", "scalein")
COST = er.COST_ROUND_TRIP
HOLD = 30
EXITS = ("hold", "trail", "trail_rsi", "trail_roc", "trail_climax", "trail_channel", "struct")
SIZES = {"flat": ((1.0, 2.0), (1.0, 2.0)), "elder": ((0.5, 3.0), (1.0, 1.5)), "anti": ((1.0, 3.0), (0.5, 1.5))}  # (trend, range)


def rsi(c, n=14):
    d = c.diff()
    up, dn = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean(), (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def broken_structure(h, l, d, w=2):
    """True at bar t when the last two swing highs and the last two swing lows known at t (confirmed w bars later) both step
    against the position (d = 1: lower high and lower low)."""
    n = len(h)
    out = np.zeros(n, bool)
    hi, lo = [], []
    for t in range(2 * w, n):
        i = t - w
        if h[i] == h[i - w:t + 1].max():
            hi.append(h[i])
        if l[i] == l[i - w:t + 1].min():
            lo.append(l[i])
        if len(hi) > 1 and len(lo) > 1:
            out[t] = d * (hi[-1] - hi[-2]) < 0 and d * (lo[-1] - lo[-2]) < 0
    return out


def beyond_channel(y, d, n=60, width=2.0):
    """Close beyond the regression line of the last n log closes by `width` residual deviations, on the trade's side."""
    s = pd.Series(y)
    x = pd.Series(np.arange(len(y), dtype=float))
    vx, cov, vy = (n * n - 1) / 12.0 * n / (n - 1), s.rolling(n).cov(x), s.rolling(n).var()
    b = cov / vx
    resid = s - (s.rolling(n).mean() + b * (n - 1) / 2.0)
    dev = np.sqrt((vy - b * cov).clip(lower=1e-14))
    return np.asarray((d * resid > width * dev).fillna(False), bool)


def exit_flags(df, a, d):
    c, h, l, o, v = (df[k].astype(float) for k in ("Close", "High", "Low", "Open", "Volume"))
    r, roc = rsi(c), c / c.shift(10) - 1
    if d < 0:
        r, roc = 100 - r, -roc
    climax = (v > 3 * v.shift(1).rolling(20).mean()) & ((h - l) > 2 * pd.Series(a, index=df.index)) & (d * (c - o) > 0)
    f = {"trail_rsi": (r < 70) & (r.shift(1) >= 70), "trail_roc": (roc < 0) & (roc.shift(1) >= 0), "trail_climax": climax}
    f = {k: np.asarray(x.fillna(False), bool) for k, x in f.items()}
    f["trail_channel"] = beyond_channel(np.log(c.where(c > 0)).to_numpy(), d)
    f["struct"] = broken_structure(h.to_numpy(), l.to_numpy(), d)
    return f


def sim(ohlc, a, bad, entry, d, k_of, exitf=None, trail=False):
    """k_of(signal bar) = (size, ATR multiple). Entry next open, gap-aware stop, exits at the close."""
    o, h, l, c = ohlc
    n, out, free = len(c), [], 0
    for s in np.flatnonzero(entry):
        if s < free or s + 1 >= n or not a[s] > 0 or bad[s + 1]:
            continue
        e = s + 1
        px = o[e]
        size, k = k_of(s)
        stop = px - d * k * a[s]
        best, got, glitch = px, None, False
        for j in range(e, min(n, e + HOLD)):
            if bad[j]:
                glitch = True
                break
            if d * ((l[j] if d > 0 else h[j]) - stop) <= 0:
                got = (stop if j == e else (min(o[j], stop) if d > 0 else max(o[j], stop)), "stop")
                break
            if exitf is not None and exitf[j] and j > e:
                got = (c[j], "rule_exit")
                break
            if j == e + HOLD - 1:
                got = (c[j], "max_hold")
                break
            if trail:
                best = max(best, c[j]) if d > 0 else min(best, c[j])
                t = best - d * 3 * a[s]
                stop = max(stop, t) if d > 0 else min(stop, t)
        free = j
        if got and not glitch:
            out.append({"ret": float(size * (d * (got[0] - px) / px - COST)), "hold": j - e + 1, "reason": got[1]})
    return out


def sim_scale(ohlc, a, bad, d, k, dip):
    """dip None = all in at the breakout."""
    o, h, l, c = ohlc
    hi, lo = pd.Series(h).shift(1).rolling(20).max().to_numpy(), pd.Series(l).shift(1).rolling(20).min().to_numpy()
    top, bot = (hi, lo) if d > 0 else (lo, hi)
    with np.errstate(invalid="ignore"):
        rng = (hi - lo) <= 5 * a
        brk = d * (c - top) > 0
        near = ~brk & (d * (c - (bot + 0.75 * (top - bot))) >= 0)
    start = rng & (brk if dip is None else (brk | near))
    n, out, free = len(c), [], 0
    for s in np.flatnonzero(start):
        if s < free or s + 1 >= n or not a[s] > 0 or bad[s + 1]:
            continue
        e = s + 1
        parts = [(o[e], 1.0 if dip is None else (2 / 3 if brk[s] else 1 / 3))]
        level, broke = top[s], s if brk[s] else None
        stop, got, glitch, add = o[e] - d * k * a[s], None, False, None
        for j in range(e, min(n, e + HOLD)):
            if bad[j]:
                glitch = True
                break
            if add is not None:
                parts.append((o[j], add))
                add = None
            if d * ((l[j] if d > 0 else h[j]) - stop) <= 0:
                got = (stop if j == e else (min(o[j], stop) if d > 0 else max(o[j], stop)), "stop")
                break
            if dip is not None and broke is not None and len(parts) < 3 and j > broke + 1 and j <= broke + 10 and sum(q for _, q in parts) < 0.99:
                lim = level + d * dip * a[s]
                if d * ((l[j] if d > 0 else h[j]) - lim) <= 0:
                    parts.append(((min(o[j], lim) if d > 0 else max(o[j], lim)), 1 / 3))
            if j == e + HOLD - 1:
                got = (c[j], "max_hold")
                break
            if dip is not None and broke is None and d * (c[j] - level) > 0:
                broke, add = j, 1 / 3
        free = j
        if got and not glitch:
            out.append({"ret": float(sum(q * (d * (got[0] - p) / p - COST) for p, q in parts)), "hold": j - e + 1,
                        "reason": f"{got[1]}_{len(parts)}parts"})
    return out


def run_symbol(df, family, tf, aggs):
    ohlc = tuple(df[k].to_numpy(float) for k in ("Open", "High", "Low", "Close"))
    a = er.atr(df).to_numpy()
    bad = er.bad_bar_mask(ohlc[0], ohlc[3], ohlc[1], ohlc[2])

    def add(variant, direction, params, trades):
        if trades:
            er.add_trades(aggs.setdefault(er.make_tag("bookexit", variant, direction, tf, params), er.new_agg()), trades)

    for direction, d in (("long", 1), ("short", -1)):
        if family == "scalein":
            for k in er.ATR_MULTS:
                add("scalein_allin", direction, {"atr": k}, sim_scale(ohlc, a, bad, d, k, None))
                for dip in (0.0, 0.5):
                    add("scalein_third1", direction, {"atr": k, "dip": dip}, sim_scale(ohlc, a, bad, d, k, dip))
            continue
        flags = exit_flags(df, a, d) if family == "exits" else None
        trend = (er.adx_di(df)[0] > 25).to_numpy() if family == "regime" else None
        for base, bf in BASES.items():
            ent = np.asarray(bf(df)[direction], bool)
            if not ent.any():
                continue
            if family == "regime":
                for v, (tr, rg) in SIZES.items():
                    add(f"{base}_regime_{v}", direction, {"adx": 25}, sim(ohlc, a, bad, ent, d, lambda s, tr=tr, rg=rg: tr if trend[s] else rg))
                continue
            for k in er.ATR_MULTS:
                for v in EXITS:
                    add(f"{base}_{v}", direction, {"atr": k}, sim(ohlc, a, bad, ent, d, lambda s, k=k: (1.0, k), flags.get(v), v.startswith("trail")))


def main(argv=None):
    return drv.run(argv, FAMILIES, run_symbol)


if __name__ == "__main__":
    sys.exit(main())
