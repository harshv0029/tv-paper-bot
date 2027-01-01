"""B-2374 / B-2377 (user 2027-01-02: "check till book 68 and finish all of them diligently"): the daily index rules of books 46, 58, 60, 64, 67 and 68 that
earn on both NIFTY and BANKNIFTY, 2008 to 2026. Judged on the last finished daily candles, traded 09:20 to 10:15 the next session by market_day.py: one lot
of the index future on paper and, when every limit holds, in real money; `put` = a bought put stands in when the same-day future is refused (only where the
put itself made 1.23 or more, View 1's limit, on exchange prices 2021-26). events() is used by the replay docs/research/books_26_68/index_rules.py and by the live bot."""
from __future__ import annotations

MIN_DAYS = 210
RULES = {   # event -> side, stop x ATR14, sessions (0 = out the same day), indices with a put, tag stem, what it says
    "turn_short": (-1, 1.0, 0, ("BANKNIFTY",), "book64_idx__turndown_bull", "the 10-day average of the daily moves turned down in a rising market"),
    "false_high_short": (-1, 1.0, 0, (), "book60_idx__falsehigh_bull", "a new 10-day high of under 2% failed in a rising market"),
    "moon_short": (-1, 1.5, 0, ("NIFTY", "BANKNIFTY"), "book67_idx__beforenewmoon_bull", "three to four days before the new moon in a rising market"),
    "stoch_short": (-1, 1.5, 0, (), "book33_idx__stochdown80_bear", "stochastic fell through 80 under the 50-day average"),
    "low2_short": (-1, 1.0, 0, (), "book68_idx__low2atema_bull", "second lower low at a falling 20-day average"),
    "gap_tuesday_short": (-1, 1.0, 0, (), "book58_idx__gapover3dhigh_wed", "Tuesday closed up and today opened over the 3-day high"),
    "moon_long": (1, 2.5, 3, (), "book67_idx__beforenewmoon_bear", "three to four days before the new moon in a falling market"),
    "fall_long": (1, 4.0, 10, (), "book66_idx__fall2d5pct_bull", "fell 2.5% or more in a day in a rising market"),
    "macddiv_long": (1, 1.0, 10, (), "book46_idx__macddivergence", "MACD turned up at a higher low while the index made a lower one"),
    "stoch_long": (1, 2.5, 5, (), "book33_idx__stochup20_bull", "stochastic rose through 20 over the 50-day average"),
    "rev6_long": (1, 4.0, 10, (), "book58_idx__sixdayreversal", "closed over the last 3 closes within 3 days of a close under the 6-day low"),
    "rsi_yield_long": (1, 4.0, 20, (), "book58_idx__rsi8up40_yieldfalling", "RSI 8 rose through 40 while the US 10-year yield is under its 200-day average")}
ONLY = {"gap_tuesday_short": ("NIFTY",)}     # BANKNIFTY 1.08 over all years, 0.5 since 2021


def _num(x):
    return f"{x:g}".replace(".", "d")


INDEX = {f"{stem}_{u.lower()}__{'long' if sd > 0 else 'short'}__1d__atr{_num(k)}_{f'h{hold}' if hold else 'sameday'}__v1":
         {"u": u, "side": sd, "event": f"{e}:{u}", "stop": None, "atr_k": k, "hold": hold, "put": u in puts, "say": say}
         for e, (sd, k, hold, puts, stem, say) in RULES.items() for u in ONLY.get(e, ("NIFTY", "BANKNIFTY"))}


def moon_age(days):
    """Days since the mean new moon (within about 14 hours of the true one)."""
    import pandas as pd
    return pd.Series((days - pd.Timestamp("2000-01-06 18:14")).total_seconds() / 86400 % 29.530588853, days)


def events(d, tnx=None):
    """d: one index's daily candles (o, h, l, c by day); tnx: US 10-year yield by day. A True / False column for each rule, judged at that day's close."""
    import numpy as np
    import pandas as pd
    o, h, l, c = (np.log(d[k].astype(float)) for k in "ohlc")  # noqa: E741
    raw, pc, r = d["c"].astype(float), c.shift(), h - l
    hi, lo, ma = (lambda x, n: x.rolling(n).max()), (lambda x, n: x.rolling(n).min()), (lambda x, n: x.rolling(n).mean())
    ema = lambda x, n: x.ewm(span=n, adjust=False, min_periods=n).mean()                                                 # noqa: E731
    atr, ch, s200 = ma(np.maximum(h, pc) - np.minimum(l, pc), 14), c - pc, ma(raw, 200)
    bull, bear = raw > s200, raw < s200
    out = {}
    e10 = ema(ch, 10)
    out["turn_short"] = bull & (e10.shift() > e10.shift(2)) & (e10 < e10.shift()) & (e10 > 0)
    top = hi(h, 10).shift(2)
    out["false_high_short"] = bull & (hi(h, 2) > top) & (hi(h, 2) < top + .02) & (c < top) & (c < pc)
    a = moon_age(d.index)
    near = (a > 25.53) & (a <= 27.53)
    near &= ~near.shift(1, fill_value=False)
    out["moon_short"], out["moon_long"] = near & bull, near & bear
    k = ma(100 * (c - lo(l, 14)) / (hi(h, 14) - lo(l, 14)), 3)
    out["stoch_long"] = (k > 20) & (k.shift() <= 20) & (c > ma(c, 50))
    out["stoch_short"] = (k < 80) & (k.shift() >= 80) & (c < ma(c, 50))
    e20 = ema(c, 20)
    low1 = (l < l.shift()) & (l.shift() > l.shift(2))
    two = low1 & (low1.astype(float).rolling(8).sum() >= 2) & (hi(h, 3) >= e20 - .25 * atr) & (e20 < e20.shift(5)) & (lo(l, 20).shift() <= lo(l, 20)) & (c < l.shift())
    out["low2_short"] = bull & two & ~(two.astype(float).shift().rolling(5).max() > 0)
    out["gap_tuesday_short"] = pd.Series(d.index.dayofweek == 1, d.index) & (ch > 0)
    out["fall_long"] = bull & (ch < -.025) & (ch.shift() > -.025)
    macd = ema(c, 12) - ema(c, 26)
    sig = ema(macd, 9)
    out["macddiv_long"] = (macd > sig) & (macd.shift() <= sig.shift()) & (lo(l, 10) < lo(l, 20).shift(10)) & (macd > lo(macd, 20).shift(10))
    low6 = (raw < lo(d["l"], 6).shift()).astype(float)
    out["rev6_long"] = (raw > hi(raw, 3).shift()) & (low6.shift().rolling(3).max() > 0)
    w, dr = (lambda x: x.ewm(alpha=1 / 8, adjust=False).mean()), raw.diff()
    rsi = 100 - 100 / (1 + w(dr.clip(lower=0)) / w((-dr).clip(lower=0)))
    y = pd.Series(np.nan, d.index) if tnx is None else tnx.reindex(d.index.union(tnx.index)).ffill().reindex(d.index)
    out["rsi_yield_long"] = (rsi > 40) & (rsi.shift() <= 40) & (y < ma(y, 200))
    return pd.DataFrame({e: v.fillna(False).astype(bool) for e, v in out.items()})


def atr_pct(d) -> float:
    """ATR14 of the last candle in % of its close."""
    import numpy as np
    pc = d["c"].shift()
    return float((np.maximum(d["h"], pc) - np.minimum(d["l"], pc)).tail(14).mean() / d["c"].iloc[-1] * 100)


def today(frames: dict, tnx) -> dict:
    """frames: {"NIFTY": candles, "BANKNIFTY": candles}, finished up to yesterday -> events, ATR in % and the 3-day high of each."""
    out = {"events": set(), "atr_pct": {}, "high3": {}}
    for u, d in frames.items():
        if len(d) < MIN_DAYS:
            raise ValueError(f"{u}: {len(d)} daily candles, {MIN_DAYS} wanted")
        last = events(d, tnx).iloc[-1]
        out["events"] |= {f"{e}:{u}" for e in last.index[last] if u in ONLY.get(e, (u,))}
        out["atr_pct"][u], out["high3"][u] = atr_pct(d), float(d["h"].tail(3).max())
    return out
