"""B-2194: combinations of proven entries and filters on futures, PAPER ONLY (Views 8 and 9). The rules, the list of wired
combinations and the nightly signal list. Research: docs/research/combos_b2194_20261224.py (same functions).

A combination is wired when the MEDIAN of its 55 stop / exit cells is above PFnet 1.00 at 0.10% cost, in both halves of 2021-2026, on
100+ trades (index: 30+ of 16 cells), and above buying on ordinary days. Every wired one uses the same cell, chosen before looking:
stop 4 ATR14 from entry, no target, out at the close of day 20 (index 20-day highs: 1.5 ATR and 3 days).
oi_washout.py opens, stops, rolls and closes the trades; scripts/oi_washout_signals.py writes the list every night."""
from __future__ import annotations

import numpy as np

import unwired_rules


def _pd():
    import pandas
    return pandas


STOCK = {  # entry -> filters: the 26 stock-future combinations that passed
    ("roll10", 1): ("oidn5", "vixlo14", "mktdn", "rsweak", "rsstrong"), ("roll10", -1): ("oiup5",), ("flush4", 1): ("vixhi20", "oidn5"),
    ("brk55oi", 1): ("rollbot", "rolltop", "rsweak", "mktdn"), ("brk55oi", -1): ("mktdn",), ("brk20", 1): ("vixhi20",),
    ("washout", 1): ("rollbot", "vixlo14", "rsstrong", "rsweak", "rolltop", "mktdn"), ("zigzag10", 1): ("rsstrong", "rollbot", "mktup", "oidn5", "mktdn", "rolltop")}
HEDGES = {None: "none", 0.0: "atm", 0.02: "otm2", 0.05: "otm5"}
ENTRY_TEXT = {"roll10": "among the 10 highest (short: lowest) roll returns on the first session of the month", "flush4": "first up day after a fall of 4 ATR",
              "brk55oi": "first close beyond the 55-day range against the trend side while open interest falls 5%", "brk20": "first close beyond the 20-day range",
              "washout": "open interest down 10% and price down in 5 days", "zigzag10": "10% off the last low"}


def _rules():
    out = {}
    for (e, side), flts in STOCK.items():
        for f in flts:
            d = "long" if side == 1 else "short"
            out[f"{e}__{f}_mr__{d}__1d__atr4d0_exitfixed_fb2194_hold20__v1"] = {"key": f"{e}|{f}|{d}", "atr_k": 4.0, "hold": 20, "src": f"{e}_{f}", "be": None, "side": side,
                                                                                 "view": 8, "hedge": None}
    for f in ("none", "mktup"):
        for off, h in HEDGES.items():
            out[f"idxbrk20__{f}_{h}__long__1d__atr1d5_exitclose_fb2194_hold3__v1"] = {"key": f"idx|{f}|long", "atr_k": 1.5, "hold": 3, "src": f"idxbrk20_{f}", "be": None, "side": 1,
                                                                                       "view": 8 if off is None else 9, "hedge": off}
    return out


RULES = _rules()
MARK_EVERY_S = 1800      # about 290 open rows: marked every half hour, so the Upstash copy of the table is not sent every few minutes


def fresh(a):
    a = np.asarray(a, bool)
    return a & ~np.r_[False, a[:-1]]


def roll(x, w, how):
    return getattr(_pd().Series(x).rolling(w, min_periods=w), how)().to_numpy()


def lagged(x, k):
    return np.r_[np.full(k, np.nan), x[:-k]]


def market(dates, n, v):
    """1 = NIFTY (close series n) over its 50-day mean, 0 = under, and India VIX (v), both at that day's close, on `dates`."""
    d = _pd().DatetimeIndex(dates)
    up = (n > n.rolling(50).mean()).astype(float).reindex(d, method="ffill").to_numpy()
    return up, v.reindex(d, method="ffill").to_numpy()


@np.errstate(all="ignore")
def entries_filters(xs, market_of):
    """Per symbol: {entry: (long signal, short signal)} and {filter: (allowed long, allowed short)}. A filter names the market state; for
    a short the state is mirrored only where the idea itself is mirrored (strong / weak stock, roll return)."""
    G = _pd().DataFrame({x.sym: _pd().Series((np.log(x.g.s1 / x.g.s2) * 365 / (x.g.e2 - x.g.e1).dt.days).to_numpy(), x.g.date) for x in xs}).sort_index()
    G = G.where(G.abs() < 1)
    rk, rlow = G.rank(axis=1, ascending=False), G.rank(axis=1)
    pc = G.rank(axis=1, pct=True)
    mom = _pd().DataFrame({x.sym: _pd().Series(x.c / lagged(x.c, 60), x.g.date) for x in xs}).sort_index().rank(axis=1, pct=True)
    first = set(_pd().Series(G.index, G.index).groupby(G.index.to_period("M")).first())
    for x in xs:
        d = x.g.date
        oi5, mv = x.oi / lagged(x.oi, 5) - 1, x.c - lagged(x.c, 5)
        lo55, hi55, lo20, hi20 = lagged(roll(x.l, 55, "min"), 1), lagged(roll(x.h, 55, "max"), 1), lagged(roll(x.l, 20, "min"), 1), lagged(roll(x.h, 20, "max"), 1)
        z = unwired_rules.zigzag(x.c, 0.1)
        dc = np.r_[0, np.diff(x.c)]
        up_, dn_ = (_pd().Series(np.clip(s * dc, 0, None)).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean().to_numpy() for s in (1, -1))
        rsi = 100 * up_ / (up_ + dn_)
        pcl, patr = lagged(x.c, 1), lagged(x.atr, 1)
        m1 = d.isin(first).to_numpy()
        big = 0.5 * x.atr * np.sqrt(5)
        e = {"washout": (fresh((oi5 <= -0.10) & (mv < -big)), fresh((oi5 <= -0.10) & (mv > big))),
             "brk55oi": (fresh(x.c < lo55) & (oi5 < -0.05), fresh(x.c > hi55) & (oi5 < -0.05)),
             "zigzag10": (z == 1, z == -1),
             "rsi20": ((rsi > 20) & (lagged(rsi, 1) <= 20), (rsi < 80) & (lagged(rsi, 1) >= 80)),
             "brk20": (fresh(x.c > hi20), fresh(x.c < lo20)),
             "flush4": (((lagged(roll(x.c, 10, "max"), 2) - pcl) / patr >= 4) & (x.c > pcl) & (x.c > x.o), ((pcl - lagged(roll(x.c, 10, "min"), 2)) / patr >= 4) & (x.c < pcl) & (x.c < x.o)),
             "roll10": (m1 & (rk[x.sym].reindex(d).to_numpy() <= 10), m1 & (rlow[x.sym].reindex(d).to_numpy() <= 10))}
        up, vix = market_of(d)
        q, r = pc[x.sym].reindex(d).to_numpy(), mom[x.sym].reindex(d).to_numpy()
        one = np.ones(x.n, bool)
        f = {"none": (one, one), "vixhi20": (vix >= 20,) * 2, "vixlo14": (vix < 14,) * 2, "mktup": (up == 1,) * 2, "mktdn": (up == 0,) * 2, "oidn5": (oi5 <= -0.05,) * 2,
             "oiup5": (oi5 >= 0.05,) * 2, "rolltop": (q >= 0.67, q <= 0.33), "rollbot": (q <= 0.33, q >= 0.67), "rsstrong": (r >= 0.67, r <= 0.33), "rsweak": (r <= 0.33, r >= 0.67)}
        yield x, e, f


def series(f, min_days=250):
    """{symbol: joined daily series of the near future} from fno_nse future rows (date, sym, exp, o, h, l, c, settle, vol, oi, doi, lot). Near =
    the first contract with more than 3 calendar days left; every day's move is measured inside one contract."""
    pd = _pd()
    f = f[["date", "sym", "exp", "o", "h", "l", "c", "settle", "vol", "oi", "doi", "lot"]].copy()
    f["date"], f["exp"] = pd.to_datetime(f.date), pd.to_datetime(f.exp)
    f = f[(f.exp - f.date).dt.days > 3].drop_duplicates(["sym", "exp", "date"]).sort_values(["sym", "exp", "date"])
    f["ps"] = f.groupby(["sym", "exp"]).settle.shift()
    f = f.sort_values(["sym", "date", "exp"])
    f["k"] = f.groupby(["sym", "date"]).cumcount()
    tot = f.groupby(["sym", "date"]).agg(vol=("vol", "sum"), oi=("oi", "sum"), doi=("doi", "sum"))
    w = {k: f[f.k == k].set_index(["sym", "date"]) for k in (0, 1, 2)}
    x = w[0][["o", "h", "l", "c", "settle", "ps", "exp", "lot"]].rename(columns={"settle": "s1", "exp": "e1", "c": "last"}).join(tot)
    for k in (1, 2):
        x = x.join(w[k][["settle", "exp", "vol"]].rename(columns={"settle": f"s{k + 1}", "exp": f"e{k + 1}", "vol": f"v{k + 1}"}))
    out = {}
    for s, g in x.reset_index().groupby("sym"):
        if len(g) < min_days:
            continue
        g = g.reset_index(drop=True)
        r = (g.s1 / g.ps).to_numpy(float)
        g["bad"] = ~np.isfinite(r) | (np.abs(r - 1) > 0.25) | (g.o <= 0)
        r = np.where(np.isfinite(r) & (np.abs(r - 1) <= 0.25), r, 1.0)
        lev = 100 * np.cumprod(r)
        for k in "ohl":
            v = g[k].to_numpy(float)
            g[k] = np.where(v > 0, lev * v / g.s1, lev)
        g["raw"], g["c"] = g.s1, lev
        g["h"], g["l"] = g[["h", "o", "c"]].max(axis=1), g[["l", "o", "c"]].min(axis=1)
        out[s] = g
    return out


def book(series):
    """{symbol: frame of futures_series build()} -> list of namespaces, one per symbol."""
    from types import SimpleNamespace
    out = []
    for s, g in series.items():
        x = SimpleNamespace(**{k: g[k].to_numpy(float) for k in "ohlc"}, v=g.vol.to_numpy(float), oi=g.oi.to_numpy(float), n=len(g), sym=s, g=g)
        x.atr = unwired_rules.atr14(x.h, x.l, x.c)
        out.append(x)
    return out


def todays(stocks, index, nifty, vix, day) -> dict:
    """{rule key: [{sym, close, atr, why}]} of the wired combinations that fire on `day`. stocks / index = futures series by symbol.
    Prices are the near future's own settlement."""
    pd, out = _pd(), {}
    day = pd.Timestamp(day)
    want = {r["key"] for r in RULES.values()}
    of = lambda d: market(d, nifty, vix)  # noqa: E731
    for xs, idx in ((book(stocks), False), (book(index), True)):
        for x, e, f in entries_filters(xs, of) if xs else ():
            if not x.n or pd.Timestamp(x.g.date.iloc[-1]) != day or x.g.bad.iloc[-1] or not x.atr[-1] > 0:
                continue
            k = float(x.g.raw.iloc[-1]) / x.c[-1]
            row = {"sym": x.sym, "close": round(float(x.g.raw.iloc[-1]), 4), "atr": round(float(x.atr[-1] * k), 4)}
            for key in want:
                name, flt, d = key.split("|")
                if (name == "idx") != idx:
                    continue
                i = 0 if d == "long" else 1
                name = "brk20" if idx else name
                if e[name][i][-1] and f[flt][i][-1]:
                    out.setdefault(key, []).append(dict(row, why=ENTRY_TEXT[name] + ("" if flt == "none" else f", filter {flt}")))
    return out
