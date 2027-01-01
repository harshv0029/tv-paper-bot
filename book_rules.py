"""B-2373 (user 2027-01-02: "check till book 68 and finish all of them diligently"): the coded daily rules of books 26 to 68 that earn after costs and
beat other shares bought or sold on the same days. One set of functions for the replay, the nightly list of View 8 (oi_washout.py) and the swing shares
(book_shares.py). Everything is judged on finished daily candles; prices are taken as logs, so a sell rule is its buy rule on the mirrored chart."""
from __future__ import annotations

MIN_DAYS = 255          # the 250-day high and the 200-day mean need them
FUT = {   # tag -> (list, stop x ATR14, sessions, target x stop, side), as oi_washout.SETUP_RULES
    "book59_fut__reclaim100ma_downtrend__long__1d__atr4d0_exitfixed_h20__v1": ("b59_reclaim100", 4.0, 20, None, 1),
    "book60_fut__up3break20__long__1d__atr4d0_tp1d5R_h20__v1": ("b60_up3break", 4.0, 20, 1.5, 1),
    "book39_fut__ma5over150_downtrend__long__1d__atr4d0_exitfixed_h20__v1": ("b39_ma5_150", 4.0, 20, None, 1),
    "book60_fut__gapdownfilled__long__1d__atr4d0_tp1R_h10__v1": ("b60_gapfill", 4.0, 10, 1, 1),
    "book26_fut__reclaim200ma__long__1d__atr1d0_exitfixed_h20__v1": ("b26_reclaim200", 1.0, 20, None, 1),
    "book38_fut__threegapsdown__long__1d__atr4d0_tp1d5R_h20__v1": ("b38_threegaps", 4.0, 20, 1.5, 1),
    "book31_fut__outsideday_uptrend__long__1d__atr4d0_tp3R_h5__v1": ("b31_outside", 4.0, 5, 3, 1),
    "book68_fut__first20ematouch__long__1d__atr4d0_tp3R_h10__v1": ("b68_touch20", 4.0, 10, 3, 1),
    "book65_fut__stochboll_uptrend__long__1d__atr4d0_tp1R_h5__v1": ("b65_stochboll", 4.0, 5, 1, 1),
    "book68_fut__failedbreakdown_uptrend__long__1d__atr4d0_tp1d5R_h5__v1": ("b68_failedbreak", 4.0, 5, 1.5, 1),
    "book66_fut__fall5pct_downtrend__long__1d__atr4d0_tp1d5R_h10__v1": ("b66_fall5_down", 4.0, 10, 1.5, 1),
    "book57_fut__pullback2barhigh_uptrend__long__1d__atr0d5_exitfixed_h20__v1": ("b57_pullback", 0.5, 20, None, 1),
    "book65_fut__upperwick_downtrend__short__1d__atr0d5_tp3R_h5__v1": ("b65_wick_short", 0.5, 5, 3, -1),
    "book54_fut__volmacross_uptrend__short__1d__atr1d5_tp1R_h20__v1": ("b54_volma_short", 1.5, 20, 1, -1),
    "book39_fut__ma5under150_uptrend__short__1d__atr1d0_tp1d5R_h10__v1": ("b39_ma5_150_short", 1.0, 10, 1.5, -1)}
SHARE = {   # tag -> list; 4 x ATR stop, sold after 20 sessions (book_shares.py)
    "book39_share__ma5over150_downtrend__long__1d__atr4d0_h20__v1": "b39_ma5_150",
    "book66_share__fall5pct_uptrend__long__1d__atr4d0_h20__v1": "b66_fall5_up",
    "book68_share__first20ematouch__long__1d__atr4d0_h20__v1": "b68_touch20",
    "book46_share__macddivergence_downtrend__long__1d__atr4d0_h20__v1": "b46_macddiv",
    "book46_share__rsidivergence_downtrend__long__1d__atr4d0_h20__v1": "b46_rsidiv",
    "book68_share__doublebottom_uptrend__long__1d__atr4d0_h20__v1": "b68_doublebottom",
    "book59_share__reclaim100ma_downtrend__long__1d__atr4d0_h20__v1": "b59_reclaim100",
    "book38_share__threegapsdown_downtrend__long__1d__atr4d0_h20__v1": "b38_threegaps_down"}
SAY = {"b59_reclaim100": "closed back over the 100-day average, above the 200-day one, 50-day one falling", "b60_up3break": "up 3% or more to a 20-day high on 1.5 x volume, rising share",
       "b39_ma5_150": "the 5-day average crossed 1% over the 150-day one, 50-day one falling", "b60_gapfill": "opened 2% under yesterday's low and closed back over it",
       "b26_reclaim200": "dipped under a rising 200-day average and closed back over it", "b38_threegaps": "third gap down in 8 sessions",
       "b38_threegaps_down": "third gap down in 8 sessions, falling share", "b31_outside": "outside day at a 10-day low closed over yesterday's high, rising share",
       "b68_touch20": "first touch of the 20-day average after 20 days above it, rising share", "b65_stochboll": "back from the lower Bollinger band with stochastic up through 20, rising share",
       "b68_failedbreak": "a break of the 20-day low failed the next day, rising share", "b66_fall5_down": "fell 5% or more in a day, falling share",
       "b66_fall5_up": "fell 5% or more in a day, rising share", "b57_pullback": "pullback in a long uptrend ended above the last two highs",
       "b46_macddiv": "MACD turned up at a higher low while the price made a lower one, falling share", "b46_rsidiv": "RSI held a higher low while the price made a lower one, falling share",
       "b68_doublebottom": "double bottom near the 40-day low broken upwards, rising share", "b65_wick_short": "long upper wick at a 5-day high, falling share",
       "b54_volma_short": "the 13-day volume-weighted average fell under the 55-day one, rising share", "b39_ma5_150_short": "the 5-day average fell under the 150-day one, rising share"}


def masks(o, h, l, c, v) -> dict:  # noqa: E741
    """{list: True / False frame} for adjusted daily candles, sessions down, shares across."""
    import numpy as np
    s50, s50b = c.rolling(50).mean(), c.rolling(50).mean().shift(10)
    up, down, lg = (c > s50) & (s50 > s50b), (c < s50) & (s50 < s50b), np.log
    a, b = _long(lg(o), lg(h), lg(l), lg(c), v), _short(-lg(o), -lg(l), -lg(h), -lg(c), v)
    return {"b59_reclaim100": a["reclaim100"] & down, "b60_up3break": a["up3"] & up, "b39_ma5_150": a["ma5_150"] & down, "b60_gapfill": a["gapfill"],
            "b26_reclaim200": a["reclaim200"] & up, "b38_threegaps": a["gaps3"], "b38_threegaps_down": a["gaps3"] & down, "b31_outside": a["outside"] & up,
            "b68_touch20": a["touch20"] & up, "b65_stochboll": a["stochboll"] & up, "b68_failedbreak": a["failed"] & up, "b66_fall5_down": a["fall5"] & down,
            "b66_fall5_up": a["fall5"] & up, "b57_pullback": a["pullback"] & up, "b46_macddiv": a["macddiv"] & down, "b46_rsidiv": a["rsidiv"] & down,
            "b68_doublebottom": a["double"] & up, "b65_wick_short": b["wick"] & down, "b54_volma_short": b["volma"] & up, "b39_ma5_150_short": b["ma5_150"] & up}


def _tools():
    import numpy as np
    import pandas as pd

    def B(m):
        return m.fillna(False).astype(bool)

    def up_through(a, b):
        return B(a > b) & B(a.shift() <= (b if np.isscalar(b) else b.shift()))

    def ema(x, n):
        return x.ewm(span=n, adjust=False, min_periods=n).mean()
    return np, pd, B, up_through, ema


def _long(o, h, l, c, v) -> dict:  # noqa: E741
    np, pd, B, cross, ema = _tools()
    pc, r, out = c.shift(), h - l, {}
    atr = (np.maximum(h, pc) - np.minimum(l, pc)).rolling(14).mean()
    ch, e20, s200, s100, e200 = c - pc, ema(c, 20), c.rolling(200).mean(), c.rolling(100).mean(), ema(c, 200)
    low, high = (lambda x, n: x.rolling(n).min()), (lambda x, n: x.rolling(n).max())
    vr = v / v.rolling(20, min_periods=15).mean()          # a day filled from the exchange file has no volume: no signal on it
    out["reclaim100"] = cross(c, s100) & B(c > s200)
    out["up3"] = B(ch > .03) & B(c > high(h, 20).shift()) & B(vr > 1.5)
    out["ma5_150"] = cross(c.rolling(5).mean(), c.rolling(150).mean() + .01)
    out["gapfill"] = B(o < l.shift() - .02) & B(c > l.shift())
    out["reclaim200"] = B(low(l, 5).shift() < s200) & B(pc <= s200.shift()) & B(c > s200) & B(s200 > s200.shift(20))
    gap = B(o < l.shift())
    out["gaps3"] = gap & B(gap.astype(float).rolling(8).sum() >= 3)
    out["outside"] = B(h > h.shift()) & B(l < l.shift()) & B(c > h.shift()) & B(l.shift() <= low(l, 10).shift())
    out["touch20"] = B(low(l - e20, 20).shift() > 0) & B(l <= e20)
    k = (100 * (c - low(l, 14)) / (high(h, 14) - low(l, 14))).rolling(3).mean()
    band = c.rolling(20).mean() - 2 * c.rolling(20).std()
    out["stochboll"] = B(l.shift() < band.shift()) & cross(k, 20)
    out["failed"] = B(l.shift() < low(l, 20).shift(2)) & B(c > h.shift())
    out["fall5"] = B(ch < -.05)
    macd = ema(c, 12) - ema(c, 26)
    armed = (B(macd < 0) & B(c > e200)).astype(float)
    hit = B(armed.shift().rolling(3).max() > 0) & B(c > high(h, 2).shift()) & B(c > e200)
    out["pullback"] = hit & ~B(hit.astype(float).shift().rolling(5).max() > 0)
    out["macddiv"] = cross(macd, ema(macd, 9)) & B(low(l, 10) < low(l, 20).shift(10)) & B(macd > low(macd, 20).shift(10))
    w = lambda x: x.ewm(alpha=1 / 14, adjust=False).mean()                                                             # noqa: E731
    rsi = 100 - 100 / (1 + w(ch.clip(lower=0)) / w((-ch).clip(lower=0)))
    out["rsidiv"] = B(low(l, 5) < low(l, 20).shift(5)) & B(low(rsi, 5) > low(rsi, 20).shift(5) + 3) & B(c > h.shift())
    out["double"] = B((low(l, 5) - low(l, 10).shift(6)).abs() < .3 * atr) & B(c > high(h, 3).shift()) & B(low(l, 5) <= low(l, 40) + .5 * atr)
    return out


def _short(o, h, l, c, v) -> dict:  # noqa: E741
    """On the mirrored chart: what is a lower wick there is an upper wick here."""
    np, pd, B, cross, ema = _tools()
    r, mean = h - l, lambda n, k: (c * v).rolling(n, min_periods=k).sum() / v.rolling(n, min_periods=k).sum()
    f, g = mean(13, 10), mean(55, 45)
    return {"wick": B(np.minimum(o, c) - l > .6 * r) & B(r > .8 * r.rolling(20).mean()) & B(l <= l.rolling(5).min()), "volma": cross(f, g),
            "ma5_150": cross(c.rolling(5).mean(), c.rolling(150).mean())}


def wide(bars, day) -> dict:
    """bars: sym, ts, o, h, l, c, adj, v -> adjusted frames of the last sessions up to `day`; a share without that day's candle or with a hole is left out."""
    import numpy as np
    import pandas as pd
    day = pd.Timestamp(day)
    x = bars[bars["ts"] <= day].drop_duplicates(["sym", "ts"], keep="last")
    k = (x["adj"] / x["c"]).where(x["adj"].notna(), 1.0)
    out = {q: (x[q] * k).groupby([x["ts"], x["sym"]]).last().unstack() for q in "ohlc"}
    out["v"] = x.groupby(["ts", "sym"])["v"].last().unstack()
    days = out["c"].notna().sum(axis=1)
    days = days[days >= .5 * days.max()].index[-(MIN_DAYS + 45):]
    out = {q: f.reindex(days) for q, f in out.items()}
    keep = out["c"].tail(MIN_DAYS).notna().all() & (out["l"].tail(MIN_DAYS) > 0).all() if len(days) >= MIN_DAYS and days[-1] == day else []
    return {q: f.loc[:, keep].replace(0, np.nan) if q == "v" else f.loc[:, keep] for q, f in out.items()} if len(keep) else {}


def lists(rows: dict, bars, day, keys=None) -> dict:
    """{list: [row + why]} of `day`; rows: {sym: {...}} are the shares that may be traded."""
    names = [k for k in SAY if keys is None or k in keys]
    f = wide(bars[bars["sym"].isin(rows)], day)
    if not f:
        raise ValueError(f"books 26 to 68: no share with {MIN_DAYS} daily candles to {day}")
    m = masks(*(f[q] for q in "ohlcv"))
    return {k: [dict(rows[s], why=f"book {k[1:3]}: {SAY[k]}") for s in sorted(m[k].columns[m[k].iloc[-1]])] for k in names}
