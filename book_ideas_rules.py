"""Entry rules for four book ideas, RESEARCH ONLY (nothing imports this into the live bot). Used by unwired_rules.precompute, so
stops, exits and costs are the bot's own. A signal at bar t uses bars <= t; the trade opens at the next open. Shorts are the same
rule on reciprocal prices.
  breadth_ma cross     B-2133 (Murphy): share of the bot's stocks above their `ma`-day mean crosses back above `lo` = buy, back
                       below 100 - lo = short. Same day for every stock.
  murphy_brk close     B-2126 (Murphy): first close above the high of the last n bars. f = none / c1, c3 (close 1% or 3% above) /
                       two (a second close in a row above it) / fri (the week's last bar) / vol (volume above its 50-bar mean)
  volcontrast base7w   B-2141 (O'Neil ch. 15): close above a 7-week base at most 35% deep whose finished weeks hold one up week with
                       volume hv x the mean of the 10 weeks before it and one week with volume at most qv x that mean. hv=0: no filter
  failreset brk        B-2144 (Minervini): a breakout trade (stop sk x ATR14) that was stopped out is bought again: pivot = the first
                       close above the first level within 15 sessions; base = after 3 weeks or more, a close above every high since the
                       stop-out (within 12 weeks). At most 2 retries. first = the first entries themselves, to compare with"""
import numpy as np
import pandas as pd

BARS_DAY = {"1d": 1, "4h": 2, "1h": 7, "15m": 25, "5m": 75, "1m": 375}
_HOLD = {"1w": (12,), "1d": (30,), "4h": (30,), "1h": (40,), "15m": (40,), "5m": (40,), "1m": (60,)}
HOLDS = {"breadth_ma": {"1d": (5, 20, 60)}, "murphy_brk": _HOLD, "volcontrast": {k: _HOLD[k] for k in ("1w", "1d", "4h", "1h")},
         "failreset": {k: v for k, v in _HOLD.items() if k != "1w"}}
PARAMS = {"breadth_ma": ("cross", [{"ma": m, "lo": x} for m in (50, 150) for x in (30, 20)]),
          "murphy_brk": ("close", [{"n": n, "f": f} for n in (20, 55) for f in ("none", "c1", "c3", "two", "fri", "vol")]),
          "volcontrast": ("base7w", [{"hv": 0}] + [{"hv": h, "qv": q} for h in (1.5, 2.0, 3.0) for q in (0.5, 0.35)]),
          "failreset": ("brk", [{"kind": "first", "n": n} for n in (20, 55)] +
                        [{"kind": k, "n": n, "sk": s} for k in ("pivot", "base") for n in (20, 55) for s in (1.0, 1.5, 2.5)])}


def _weeks(index):
    i = pd.DatetimeIndex(index)
    return (i.tz_localize(None) if i.tz is not None else i).to_period("W-FRI").asi8


def breakouts(h, lo, c, v, wk, n, f):
    top = pd.Series(h).rolling(n).max().shift(1).to_numpy()
    with np.errstate(invalid="ignore"):
        above = c > top
        first = above & ~np.r_[False, above[:-1]]
        if f == "two":  # the bar after the first close, still above the level that was broken
            return np.r_[False, first[:-1] & (c[1:] > top[:-1])]
        if f in ("c1", "c3"):  # the first close that far beyond the level
            far = c >= top * (1 + int(f[1]) / 100)
            return far & ~np.r_[False, far[:-1]]
        if f == "fri":
            return above & np.r_[wk[1:] != wk[:-1], False]
        return first & (v > pd.Series(v).rolling(50).mean().to_numpy()) if f == "vol" else first


def vol_contrast(h, lo, c, v, wk, hv, qv=None):
    d = pd.DataFrame({"w": wk, "h": h, "lo": lo, "c": c, "v": v})
    w = d.groupby("w").agg(h=("h", "max"), lo=("lo", "min"), c=("c", "last"), v=("v", "sum"))
    mean = w.v.rolling(10).mean().shift(1)
    ok = pd.Series(True, w.index)
    if hv:
        heavy, quiet = (w.v >= hv * mean) & (w.c > w.c.shift(1)), w.v <= qv * mean
        ok = (heavy.rolling(7).max() > 0) & (quiet.rolling(7).max() > 0)
    # only weeks finished before the bar's own week count for the base
    base = pd.DataFrame({"top": w.h.rolling(7).max(), "low": w.lo.rolling(7).min(), "ok": ok.astype(float)}).shift(1).loc[wk]
    so_far = d.groupby("w").h.cummax()
    run_top = np.fmax(base.top.to_numpy(), so_far.groupby(d.w).shift(1).to_numpy())
    above = c > run_top
    with np.errstate(invalid="ignore"):
        return above & ~np.r_[False, above[:-1]] & (base.ok.to_numpy() > 0) & (1 - base.low.to_numpy() / run_top <= 0.35)


def fail_reset(o, h, lo, c, atr, first, n, kind, sk, hold, bars_day):
    """Signals of the second and third try of every first breakout. A new first breakout counts once the last story is over."""
    out, top, t, end = np.zeros(len(c), bool), pd.Series(h).rolling(n).max().shift(1).to_numpy(), 0, len(c)
    near, base0, far = 15 * bars_day, 15 * bars_day, 60 * bars_day
    for i in np.flatnonzero(first):
        if i < t or i + 1 >= end or not atr[i] > 0:
            continue
        level, s = top[i], i
        for retry in range(3):
            e = s + 1
            if e >= end:
                t = end
                break
            hit = np.flatnonzero(lo[e:e + hold] <= o[e] - sk * atr[s])
            if not len(hit) or retry == 2:
                t = e + (int(hit[0]) if len(hit) else hold)
                break
            j = e + int(hit[0])
            if kind == "pivot":
                q = np.flatnonzero(c[j:j + near + 1] > level) + j
            else:
                x = np.arange(j + base0, min(end, j + far))
                q = x[c[x] > np.maximum.accumulate(h[j:min(end, j + far)])[x - j - 1]] if len(x) else x
            if not len(q) or not atr[q[0]] > 0:
                t = j + (near + 1 if kind == "pivot" else far)  # the wait blocks new stories too: nobody knows yet that it ends empty
                break
            s = int(q[0])
            out[s] = True
    return out


def signal(df, tf, fam, p, atr, breadth=None):
    o, h, lo, c, v = (df[x].to_numpy(float) for x in ("Open", "High", "Low", "Close", "Volume"))
    if fam == "breadth_ma":
        if breadth is None:
            return np.zeros(len(c), int)
        b = breadth[p["ma"]].reindex(pd.DatetimeIndex(df.index)).to_numpy(float)
        q = np.r_[np.nan, b[:-1]]
        with np.errstate(invalid="ignore"):
            return ((q < p["lo"]) & (b >= p["lo"])).astype(int) - ((q > 100 - p["lo"]) & (b <= 100 - p["lo"])).astype(int)
    wk, sig = _weeks(df.index), np.zeros(len(c), int)
    for side, (O, H, LO, C, A) in ((1, (o, h, lo, c, atr)), (-1, (1 / o, 1 / lo, 1 / h, 1 / c, atr / c ** 2))):  # noqa: E741
        if fam == "murphy_brk":
            s = breakouts(H, LO, C, v, wk, p["n"], p["f"])
        elif fam == "volcontrast":
            s = vol_contrast(H, LO, C, v, wk, p["hv"], p.get("qv"))
        else:
            s = breakouts(H, LO, C, v, wk, p["n"], "none")
            if p["kind"] != "first":
                s = fail_reset(O, H, LO, C, A, s, p["n"], p["kind"], p["sk"], _HOLD[tf][0], BARS_DAY[tf])
        sig[s & (sig == 0)] = side
    return sig


def breadth_table(closes, mas=(50, 150), min_stocks=50):
    """{ma: % of stocks above their mean, per day}. closes: day x stock table; a stock counts once it has `ma` closes."""
    out = {}
    for m in mas:
        mean = closes.rolling(m, min_periods=m).mean()
        has = (mean.notna() & closes.notna()).sum(axis=1)
        out[m] = ((closes > mean).sum(axis=1) / has * 100).where(has >= min_stocks)
    return out
