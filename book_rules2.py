"""B-2386 / B-2387 (user 2027-01-02: "Anything with pfnet >1 has to be wired for real money trade"): second pass over the 68 books. The same rules with
other lengths, on weekly candles and on 4-hour candles; kept when they beat other shares bought on the same days by more than 19 of 20 random rules do,
and are not the trades of a rule already wired. Stock futures: oi_washout.py through book_rules.FUT; shares: book_shares.py through book_rules.SHARE2.

Prices are logs, a sell rule is the buy rule on the mirrored chart. A weekly rule counts on the last session of its week only, a 4-hour rule (09:15 to 13:15,
13:15 to 15:30) when either candle of the day completes it. The trade always starts the next morning; "rising" / "falling" share = its daily candles."""
from __future__ import annotations

FUT = {   # tag -> (list, stop x ATR14 of the daily candles, sessions, target x stop, side)
    "book39_fut__ma3under125_uptrend__short__1d__atr1d5_tp1d5R_h20__v1": ("n_cross3_125_s_up", 1.5, 20, 1.5, -1),
    "book62_fut__ma20under50_downtrend__short__1d__atr1d0_tp1R_h10__v1": ("n_cross20_50_s_down", 1.0, 10, 1, -1),
    "book38_fut__gapup1d5pct_held__long__1d__atr2d5_tp1d5R_h20__v1": ("n_gapup1.5_l_all", 2.5, 20, 1.5, 1),
    "book62_fut__ma10over50_uptrend__long__1d__atr2d5_exitfixed_h20__v1": ("n_cross10_50_l_up", 2.5, 20, None, 1),
    "book39_fut__ma3over100_downtrend__long__1d__atr2d5_exitfixed_h20__v1": ("n_cross3_100_l_down", 2.5, 20, None, 1),
    "book65_fut__bollback10_uptrend__long__1d__atr1d5_exitfixed_h20__v1": ("n_bollback10_2_l_up", 1.5, 20, None, 1),
    "book62_fut__ma8over50_uptrend__long__1d__atr0d5_exitfixed_h20__v1": ("n_cross8_50_l_up", 0.5, 20, None, 1),
    "book39_fut__ma2over100_downtrend__long__1d__atr4d0_exitfixed_h20__v1": ("n_cross2_100_l_down", 4.0, 20, None, 1),
    "book39_fut__ma5under125_uptrend__short__1d__atr1d0_tp1d5R_h20__v1": ("n_cross5_125_s_up", 1.0, 20, 1.5, -1),
    "book62_fut__ma20over50_uptrend__long__1d__atr4d0_tp1R_h20__v1": ("n_cross20_50_l_up", 4.0, 20, 1, 1),
    "book65_fut__stochboll_downtrend__long__1d__atr2d5_tp1R_h10__v1": ("d_stoch_boll_l_down", 2.5, 10, 1, 1),
    "book62_fut__ma8over35_uptrend__long__1d__atr1d5_exitfixed_h20__v1": ("n_cross8_35_l_up", 1.5, 20, None, 1),
    "book54_fut__breakawaygap__long__1d__atr2d5_tp1R_h20__v1": ("d_breakaway_l_all", 2.5, 20, 1, 1),
    "book66_fut__weekfall5pct_uptrend__long__1w__atr1d5_tp1R_h20__v1": ("w_panic5_l_up", 1.5, 20, 1, 1),
    "book60_fut__weekup3break20__long__1w__atr2d5_exitfixed_h20__v1": ("w_pivot3_l_all", 2.5, 20, None, 1),
    "book45_fut__weekdip_near5yhigh_downtrend__long__1w__atr4d0_tp1R_h10__v1": ("w_near52dip_l_down", 4.0, 10, 1, 1),
    "book47_fut__weekretrace30to45__long__1w__atr1d5_tp1R_h20__v1": ("w_retrace30_l_all", 1.5, 20, 1, 1),
    "book60_fut__weekreclaim20_downtrend__long__1w__atr2d5_exitfixed_h20__v1": ("w_reclaim20_l_down", 2.5, 20, None, 1),
    "book26_fut__under200ma_downtrend__short__4h__atr1d5_exitfixed_h20__v1": ("h_heisenberg_s_down", 1.5, 20, None, -1),
    "book68_fut__reversalbar20_uptrend__short__4h__atr4d0_tp1R_h20__v1": ("p_reversal20_s_up", 4.0, 20, 1, -1),
    "book32_fut__firstpullback_uptrend__long__4h__atr2d5_tp1R_h10__v1": ("h_firstpull_l_up", 2.5, 10, 1, 1),
    "book38_fut__threegapsup_downtrend__short__4h__atr4d0_tp1R_h10__v1": ("h_gaps3_s_down", 4.0, 10, 1, -1),
    "book68_fut__spike_uptrend__long__4h__atr2d5_tp1R_h10__v1": ("h_spike_l_up", 2.5, 10, 1, 1),
    "book38_fut__threegapsdown_uptrend__long__4h__atr1d5_tp1d5R_h5__v1": ("h_gaps3_l_up", 1.5, 5, 1.5, 1),
    "book38_fut__hammer_downtrend__long__4h__atr2d5_tp3R_h20__v1": ("h_hammer_l_down", 2.5, 20, 3, 1)}
SHARE = {   # tag -> (list, stop x ATR14, sessions)
    "book47_share__threewavefall_downtrend__long__1d__atr1d0_h12__v1": ("d_3wave_l_down", 1.0, 12),
    "book65_share__under10daybollinger2d5_uptrend__long__1d__atr4d0_h20__v1": ("n_boll10_2.5_l_up", 4.0, 20),
    "book39_share__ma20over175_downtrend__long__1d__atr4d0_h20__v1": ("n_cross20_175_l_down", 4.0, 20),
    "book66_share__fall7pct_uptrend__long__1d__atr2d5_h12__v1": ("n_fall7_l_up", 2.5, 12),
    "book46_share__rsi14under10__long__1d__atr4d0_h20__v1": ("n_rsi14_10_l_all", 4.0, 20),
    "book46_share__rsi14backover10_downtrend__long__1d__atr2d5_h20__v1": ("n_rsi14_10up_l_down", 2.5, 20),
    "book46_share__rsi9under30_uptrend__long__1d__atr4d0_h4__v1": ("n_rsi9_30_l_up", 4.0, 4),
    "book38_share__threeweekgapsdown_downtrend__long__1w__atr4d0_h20__v1": ("w_gaps3_8_l_down", 4.0, 20),
    "book46_share__weekrsi14backover10__long__1w__atr4d0_h20__v1": ("w_rsi14_10up_l_all", 4.0, 20),
    "book46_share__weekrsi14under20__long__1w__atr4d0_h20__v1": ("w_rsi14_20_l_all", 4.0, 20),
    "book46_share__weekrsi9under10__long__1w__atr4d0_h20__v1": ("w_rsi9_10_l_all", 4.0, 20),
    "book46_share__weekrsi9backover10__long__1w__atr2d5_h12__v1": ("w_rsi9_10up_l_all", 2.5, 12)}
WHAT = {"cross": "the {}-day average crossed the {}-day one", "gapup1.5": "opened 1.5% over yesterday's high and closed higher", "bollback10_2": "back over the lower 10-day Bollinger band",
        "boll10_2.5": "closed 2.5 deviations under its 10-day average", "stoch_boll": "back from the lower Bollinger band with stochastic up through 20",
        "breakaway": "gap to a 20-day high on 1.5 x volume", "panic5": "fell 5% or more in the week", "pivot3": "up 3% or more in the week to a 20-week high on 1.5 x volume",
        "near52dip": "third weekly fall after a 5-year high", "retrace30": "the week closed back over the top of a 30% to 45% retracement", "reclaim20": "the week closed back over its 20-week average",
        "heisenberg": "200-candle average touched and refused (4-hour)", "reversal20": "reversal candle at a 20-candle extreme (4-hour)", "firstpull": "first pullback after a break of the 20-candle range (4-hour)",
        "gaps3": "third gap in 8 candles (4-hour)", "gaps3_8": "third weekly gap down in 8 weeks", "spike": "three strong candles running (4-hour)", "hammer": "hammer after a fall (4-hour)",
        "3wave": "8-day fall of 1.6 times three waves ended above the last two highs", "fall7": "fell 7% or more in a day", "rsi14_10": "RSI(14) under 10", "rsi14_10up": "RSI(14) back over 10",
        "rsi9_30": "RSI(9) fell under 30", "rsi14_20": "RSI(14) under 20", "rsi9_10": "RSI(9) under 10", "rsi9_10up": "RSI(9) back over 10"}
MIN_DAYS, MIN_WEEKS, MIN_H4 = 255, 60, 230


def _parts(key):
    tf, rest = key.split("_", 1)
    name, side, trend = rest.rsplit("_", 2)
    return tf, name, 1 if side == "l" else -1, trend


def _say(key):
    tf, name, side, trend = _parts(key)
    a = WHAT["cross"].format(*name[5:].split("_")).replace("crossed", "crossed over" if side > 0 else "crossed under") if name.startswith("cross") else WHAT[name]
    return ("weekly " if tf == "w" and "week" not in a else "") + a + {"up": ", rising share", "down": ", falling share", "all": ""}[trend]


SAY = {x[0]: _say(x[0]) for x in (*FUT.values(), *SHARE.values())}


def rules(o, h, l, c, v, want) -> dict:  # noqa: E741
    """{name: True / False frame} on log prices of any candle; names as in the lists. want: only these are worked out."""
    import numpy as np
    G, s = {}, lambda x, n=1: x.shift(n)
    hh, ll, sma = (lambda x, n: x.rolling(n).max()), (lambda x, n: x.rolling(n).min()), (lambda x, n: x.rolling(n).mean())

    def B(m):
        return m.fillna(False).astype(bool)

    def on(*names):
        return any(n in want for n in names)

    def over(a, b):
        return B(a > b) & B(s(a) <= s(b))
    r, pc = h - l, s(c)
    atr = sma(np.maximum(h, pc) - np.minimum(l, pc), 14)
    ch, rg20, e20 = c - pc, sma(r, 20), c.ewm(span=20, adjust=False, min_periods=20).mean()
    pos, vr, mid = (c - l) / r.where(r > 0), v / v.rolling(20, min_periods=15).mean(), (h + l) / 2

    def stoch():
        return sma(100 * (c - ll(l, 14)) / (hh(h, 14) - ll(l, 14)), 3)
    for n in want:
        if n.startswith("cross"):
            a, b = (int(x) for x in n[5:].split("_"))
            G[n] = over(sma(c, a), sma(c, b))
        elif n.startswith("rsi"):
            p, z = n[3:].split("_")
            up = z.endswith("up")
            z = float(z.replace("up", ""))
            k = 100 - 100 / (1 + ch.clip(lower=0).ewm(alpha=1 / int(p), adjust=False).mean() / (-ch).clip(lower=0).ewm(alpha=1 / int(p), adjust=False).mean())
            G[n] = (B(k > z) & B(s(k) <= z)) if up else (B(k < z) & B(s(k) >= z))
    if on("gapup1.5"):
        G["gapup1.5"] = B(o > s(h) + .015) & B(c > o)
    band = sma(c, 10) - 2 * c.rolling(10).std()
    G["bollback10_2"] = B(c > band) & B(s(c) <= s(band))
    band = sma(c, 10) - 2.5 * c.rolling(10).std()
    G["boll10_2.5"] = B(c < band) & B(s(c) >= s(band))
    G["fall7"], G["panic5"] = B(ch < -.07), B(ch < -.05)
    if on("stoch_boll"):
        k = stoch()
        G["stoch_boll"] = B(s(l) < s(sma(c, 20) - 2 * c.rolling(20).std())) & B(s(k) < 20) & B(k > 20)
    G["breakaway"] = B(l > s(h)) & B(vr > 1.5) & B(c > s(hh(h, 20)))
    G["pivot3"] = B(ch > .03) & B(c > s(hh(h, 20))) & B(vr > 1.5)
    if on("near52dip"):
        G["near52dip"] = B(s(hh(h, 10)) >= hh(h, 250)) & B(ch < 0) & B(pc < s(c, 2)) & B(s(c, 2) < s(c, 3)) & B(c > sma(c, 50))
    if on("retrace30"):
        h20, lo5 = hh(h, 20), ll(l, 5)
        sw, hl = h20 - ll(l, 40), h * np.nan
        for j in range(4, -1, -1):
            hl = hl.where(~B(s(l, j) == lo5), s(h, j))        # the high of the lowest candle of the last five
        rt = (h20 - lo5) / sw
        G["retrace30"] = B(c > hl) & B(s(c) <= s(hl)) & B(sw > 5 * atr) & B(rt >= .3) & B(rt < .45) & B(h20 >= hh(h, 40) - 1e-9)
    G["reclaim20"] = B(pc < s(e20)) & B(c > e20) & B(sma(c, 50) > s(sma(c, 50), 10))
    if on("heisenberg"):
        s200 = sma(c, 200)
        G["heisenberg"] = B(s(ll(l, 5)) < s200) & B(s(c) <= s(s200)) & B(c > s200) & B(s200 > s(s200, 20))
    G["reversal20"] = B(pos > .7) & B(c > o) & B(l < s(l)) & B(l <= ll(l, 20)) & B(r > rg20)
    bar = B(c - o > .7 * r) & B(r > 1.5 * rg20)
    G["firstpull"] = B(s((bar & B(c > s(hh(h, 20)))).astype(float)).rolling(6).max() > 0) & B(s(l) < s(l, 2)) & B(c > s(h)) & B(ll(l, 3) > s(hh(h, 20), 7) - .5 * atr)
    gap = B(o < s(l))
    G["gaps3"] = G["gaps3_8"] = gap & B(gap.astype(float).rolling(8).sum() >= 3)
    spk = B(((c - o) > .6 * r).astype(float).rolling(3).min() > 0) & B(c - s(c, 3) > 2.5 * atr)
    G["spike"] = spk & ~B(s(spk.astype(float)).rolling(5).max() > 0)
    if on("hammer"):
        d = sma(stoch(), 3)
        G["hammer"] = B(np.minimum(o, c) - l > 2 * (c - o).abs()) & B(h - np.maximum(o, c) < .15 * r) & B(s(d) < 20)
    G["3wave"] = B(s(ch.rolling(8).sum()) < -1.618 * 3 * s(atr)) & B(c > s(hh(h, 2)))
    return {n: G[n] for n in want}


def weeks(f: dict) -> dict:
    """Daily frames -> weekly ones, each dated by the last session of its week."""
    import pandas as pd
    idx = f["c"].index
    wk = idx.to_period("W-FRI")
    last = pd.DatetimeIndex(pd.Series(idx, idx).groupby(wk).last().to_numpy())
    out = {k: getattr(f[k].groupby(wk), how)() for k, how in (("o", "first"), ("h", "max"), ("l", "min"), ("c", "last"), ("v", "sum"))}
    for x in out.values():
        x.index = last
    return out


def epoch(ts):
    """Seconds since 1970 of a column that is either that already or, as market_history.load gives it, a time with its zone."""
    import pandas as pd
    return ts if pd.api.types.is_numeric_dtype(ts) else (ts - pd.Timestamp(0, tz=ts.dt.tz)) // pd.Timedelta(seconds=1)


def four_hour(bars) -> dict:
    """1h candles (sym, ts = start, o h l c v) -> two candles a day, 09:15 and 13:15 IST, overnight jumps of a split taken out."""
    import numpy as np
    import pandas as pd
    x = bars.assign(ts=epoch(bars["ts"])).drop_duplicates(["sym", "ts"]).sort_values(["sym", "ts"])
    t = x["ts"] + 19800
    m = (t % 86400) // 60
    x, t, m = (q[(m >= 555) & (m < 930)] for q in (x, t, m))
    x = x.assign(b=t // 86400 * 86400 + np.where(m < 795, 555, 795) * 60)
    x = x.groupby(["sym", "b"]).agg(o=("o", "first"), h=("h", "max"), l=("l", "min"), c=("c", "last"), v=("v", "sum")).reset_index()
    f = {k: x.pivot(index="b", columns="sym", values=k).astype(float) for k in "ohlcv"}
    ok = f["c"].notna().sum(axis=1) > .3 * f["c"].shape[1]
    f = {k: q[ok] for k, q in f.items()}
    j = f["o"] / f["c"].shift()
    k = j.where((j < .6) | (j > 1.7), 1).fillna(1)[::-1].cumprod()[::-1].shift(-1).fillna(1)
    f = {q: z * k if q != "v" else z for q, z in f.items()}
    for z in f.values():
        z.index = pd.to_datetime(z.index, unit="s")
    return f


def _logs(f, side):
    import numpy as np
    a = {k: np.log(f[k].where(f[k] > 0)) for k in "ohlc"}
    return (a["o"], a["h"], a["l"], a["c"], f["v"]) if side > 0 else (-a["o"], -a["l"], -a["h"], -a["c"], f["v"])


def masks(daily: dict, keys, h1=None) -> dict:
    """{list: True / False frame on the sessions of `daily`}. daily: adjusted o h l c v frames (sessions down, shares across); h1: 1h candles for the 4-hour rules."""
    c = daily["c"]
    s50 = c.rolling(50).mean()
    trend = {"up": (c > s50) & (s50 > s50.shift(10)), "down": (c < s50) & (s50 < s50.shift(10)), "all": c.notna()}
    src, out = {"n": daily, "d": daily}, {}
    for tf, side in sorted({(_parts(k)[0], _parts(k)[2]) for k in keys}):
        mine = [k for k in keys if (_parts(k)[0], _parts(k)[2]) == (tf, side)]
        f = src.get(tf)
        if f is None:
            f = weeks(daily) if tf == "w" else four_hour(h1) if h1 is not None and len(h1) else None
            src[tf] = f
            if tf in "hp":
                src["h"] = src["p"] = f
        if f is None:
            continue
        got = rules(*_logs(f, side), {_parts(k)[1] for k in mine})
        for k in mine:
            m = got[_parts(k)[1]]
            if tf == "p":                                     # only the candle that ends the day counts
                m = m[m.index.hour >= 13]
            if tf in "hp":
                m = m.groupby(m.index.normalize()).max()
            m = m.reindex(index=c.index, fill_value=False).reindex(columns=c.columns, fill_value=False).astype(bool)
            out[k] = m & trend[_parts(k)[3]].fillna(False).astype(bool)
    return out


def frames(bars, day, n) -> dict:
    """bars: sym, ts, o, h, l, c, adj, v -> adjusted frames of the last n sessions up to `day`; a share without that day's candle is left out."""
    import numpy as np
    import pandas as pd
    day = pd.Timestamp(day)
    x = bars[bars["ts"] <= day].drop_duplicates(["sym", "ts"], keep="last")
    k = (x["adj"] / x["c"]).where(x["adj"].notna(), 1.0)
    f = {q: (x[q] * k).groupby([x["ts"], x["sym"]]).last().unstack() for q in "ohlc"}
    f["v"] = x.groupby(["ts", "sym"])["v"].last().unstack()
    days = f["c"].notna().sum(axis=1)
    days = days[days >= .5 * days.tail(MIN_DAYS).max()].index[-n:]
    if len(days) < 80 or days[-1] != day:
        return {}
    f = {q: z.reindex(days) for q, z in f.items()}
    keep = f["c"].tail(80).notna().all()
    return {q: z.loc[:, keep].replace(0, np.nan) if q == "v" else z.loc[:, keep] for q, z in f.items()}


def lists(rows: dict, bars, day, keys, h1=None, n=1500) -> dict:
    """{list: [row + why]} of `day`. Weekly lists are made as if `day` ended its week: the live side trades them only when it did (week_end())."""
    import pandas as pd
    day, keys = pd.Timestamp(day), list(keys)
    f = frames(bars[bars["sym"].isin(rows)], day, n)
    if not f or not f["c"].shape[1]:
        raise ValueError(f"book rules, second pass: no share with 80 daily candles to {day:%Y-%m-%d}")
    late = h1 is None or not len(h1) or pd.to_datetime(epoch(h1["ts"]).max() + 19800, unit="s").normalize() < day
    todo = [k for k in keys if not (k[0] in "hp" and late)]
    m = masks(f, todo, h1)
    full = {k: f["c"].notna().sum() >= {"n": MIN_DAYS, "d": 80, "w": 5 * MIN_WEEKS}.get(k[0], 80) for k in todo}
    return {**{k: [] for k in keys}, **{k: [dict(rows[s], why=f"{SAY[k]}") for s in sorted(m[k].columns[m[k].iloc[-1] & full[k]])] for k in todo if k in m}}


def week_end(signal_day: str, today: str) -> bool:
    """True when no session of the signal's week is left: today, the next session, is in a later week."""
    import datetime as dt
    a, b = (dt.date.fromisoformat(x).isocalendar()[:2] for x in (signal_day, today))
    return a < b
