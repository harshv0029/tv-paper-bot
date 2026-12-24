"""Two-leg and basket ideas on stock futures (Chan; Lowenstein), daily settlements 2021-2026 on the joined futures series.
B-2149 same-industry pairs, B-2161 same-group pairs, B-2150 reversal basket, B-2151 roll-return ranking, B-2152 near-next calendar spread,
B-2153 opening-gap momentum on index futures, B-2166 index future far under its normal premium.
usage: python3 docs/research/futures_pairs_20261223.py fut.pkl out.csv"""
import itertools
import json
import os
import pickle
import sys

import numpy as np
import pandas as pd

sys.path[:0] = [os.getcwd(), os.path.join(os.getcwd(), "docs", "research")]
import market_history as mh  # noqa: E402

GROUPS = ["HDFCBANK HDFCLIFE HDFCAMC", "ICICIBANK ICICIPRULI ICICILIFE ICICIGI", "SBIN SBILIFE SBICARD", "BAJFINANCE BAJAJFINSV", "PFC RECLTD", "LT LTIM LTTS LTF LTM",
          "TCS TATASTEEL TATAMOTORS TATAPOWER TATACONSUM TITAN TATACHEM TATAELXSI TATACOMM TRENT INDHOTEL VOLTAS", "M&M M&MFIN TECHM",
          "ADANIENT ADANIPORTS ADANIENSOL ADANIGREEN AMBUJACEM ACC ATGL", "GRASIM ULTRACEMCO HINDALCO ABCAPITAL ABFRL IDEA", "GODREJCP GODREJPROP", "VEDL HINDZINC",
          "CHOLAFIN TIINDIA", "RELIANCE JIOFIN", "KOTAKBANK BAJAJ-AUTO", "JSWSTEEL JSWENERGY", "CONCOR IRCTC IRFC RVNL", "COALINDIA NTPC POWERGRID NHPC SJVN"]
rows = []


def pf(x):
    x = np.asarray(x, float)
    loss = -x[x < 0].sum()
    return round(float(x[x > 0].sum() / loss), 3) if loss > 0 else np.nan


def note(row, name, trades, days=None):
    """trades: list of (date opened, gross %, days held); cost in % for the whole trade, both legs."""
    t = pd.DataFrame(trades, columns=["d", "g", "h"])
    if len(t) < 10:
        rows.append(dict(row=row, test=name, n=len(t)))
        return
    late = t.d >= "2024-01-01"
    r = dict(row=row, test=name, n=len(t), days=t.d.nunique(), avg_gross=round(t.g.mean(), 3), held=round(t.h.mean(), 1), win=round(100 * (t.g > 0).mean(), 1), pf_gross=pf(t.g))
    for c in (0.10, 0.20, 0.35, 0.70):
        r[f"pf_{c:.2f}"] = pf(t.g - c)
    r["pf20_to_2023"], r["pf20_from_2024"] = pf(t.g[~late] - 0.2), pf(t.g[late] - 0.2)
    rows.append(r)


def pairs(fut, C, names, row, label):
    """Hedge ratio and spread from the last `look` days; pairs chosen on the two years before each trading year."""
    lc = np.log(C)
    day = C.index
    for look, z_in in itertools.product((20, 60), (1.0, 2.0)):
        for z_stop in (99, 5, 3.5):
            for pick in ("all", "best"):
                trades = []
                for year in range(2023, 2027):
                    tr, te = (day >= f"{year - 2}-01-01") & (day < f"{year}-01-01"), (day >= f"{year}-01-01") & (day < f"{year + 1}-01-01")
                    cand = []
                    for a, b in names:
                        x, y = lc[a], lc[b]
                        ok = (x[tr].notna() & y[tr].notna())
                        if ok.sum() < 350 or y[te].notna().sum() < 60:
                            continue
                        s = (x - y)[tr].dropna()
                        ds = s.diff().dropna()
                        lev = s.shift().loc[ds.index] - s.mean()
                        lam = (ds * lev).sum() / (lev ** 2).sum()
                        res = ds - lam * lev
                        t = lam / np.sqrt((res ** 2).mean() / (lev ** 2).sum())
                        cand.append((t, a, b))
                    cand = sorted(cand)
                    if pick == "best":
                        cand = [c for c in cand if c[0] < -2.9][:20]
                    for _t, a, b in cand:
                        x, y = lc[a], lc[b]
                        mx, my = x.rolling(look).mean(), y.rolling(look).mean()
                        beta = ((x * y).rolling(look).mean() - mx * my) / ((y * y).rolling(look).mean() - my * my)
                        beta = beta.clip(0.3, 3)
                        e = x - beta * y
                        m, sd = e.rolling(look).mean(), e.rolling(look).std()
                        z = ((e - m) / sd).to_numpy()
                        rx, ry, bt = x.diff().to_numpy(), y.diff().to_numpy(), beta.to_numpy()
                        i, idx = 0, np.flatnonzero(te)
                        pos, g, h, w, dt_in = 0, 0.0, 0, 0.0, None
                        for i in idx[:-1]:
                            if pos:
                                step = pos * (rx[i] - w * ry[i]) / (1 + w)
                                g += 0 if not np.isfinite(step) else step
                                h += 1
                                if not np.isfinite(z[i]) or pos * z[i] >= 0 or h >= 3 * look or abs(z[i]) > z_stop:
                                    trades.append((dt_in, 200 * g, h))  # % of one leg's value, both legs counted
                                    pos = 0
                            elif np.isfinite(z[i]) and z_in <= abs(z[i]) < z_stop and np.isfinite(bt[i]):
                                pos, g, h, w, dt_in = int(-np.sign(z[i])), 0.0, 0, bt[i], day[i]
                        if pos:
                            trades.append((dt_in, 200 * g, h))
                note(row, f"{label} look{look} in{z_in:g}sd stop{'none' if z_stop > 9 else z_stop} pairs={pick}", trades)


def basket(O, C, liquid):
    r = C.pct_change()
    r = r.where(r.abs() < 0.2)
    for n in (0, 5, 10):
        for name, sig, pay in (("close to close", r, r.shift(-1)), ("open gap, sold at the close", O / C.shift() - 1, C / O - 1)):
            sig, pay = sig.where(liquid), pay.where(pay.abs() < 0.2)
            w = -(sig.sub(sig.mean(axis=1), axis=0))
            if n:
                k = w.rank(axis=1)
                w = (k <= n).astype(float).mul(-1) + (k > k.max(axis=1).to_numpy()[:, None] - n).astype(float)
            w = w.div(w.abs().sum(axis=1), axis=0)
            g = (w * pay).sum(axis=1)[sig.notna().sum(axis=1) > 50] * 100
            turn = (w - w.shift().fillna(0)).abs().sum(axis=1).loc[g.index] if name.startswith("close") else pd.Series(2.0, g.index)
            for c in (0.10, 0.35):
                net = g - turn * c / 2
                late = g.index >= "2024-01-01"
                rows.append(dict(row="B-2150", test=f"basket {name}, {'all stocks' if not n else f'{n} + {n}'}", n=len(g), avg_gross=round(g.mean(), 4), pf_gross=pf(g), cost=c,
                                 avg_net=round(net.mean(), 4), pf_net=pf(net), pf20_to_2023=pf(net[~late]), pf20_from_2024=pf(net[late])))


def basket_first_hour(names):
    """The open-gap basket as it can really be traded: the gap is known at 09:15 IST, shares bought and sold at 10:15 (or at the second
    1h close), out at the close. Cash prices, 1h candles since January 2024."""
    d = mh.load("1h", [s + ".NS" for s in names], "2024-01-01")
    d["day"], d["k"] = d.ts.dt.normalize(), d.groupby(["sym", d.ts.dt.normalize()]).cumcount()
    P = {k: d[d.k == k].pivot(index="day", columns="sym", values="c") for k in (0, 1)}
    o = d[d.k == 0].pivot(index="day", columns="sym", values="o")
    cl = d.groupby(["day", "sym"]).c.last().unstack()
    gap_ = o / cl.shift() - 1
    for start, name in ((o, "at the 09:15 price itself"), (P[0], "from 10:15 IST"), (P[1], "from 11:15 IST")):
        sig, pay = gap_.where(gap_.abs() < 0.2), (cl / start - 1)
        pay = pay.where(pay.abs() < 0.2)
        for n in (0, 5, 10):
            w = -(sig.sub(sig.mean(axis=1), axis=0))
            if n:
                k = w.rank(axis=1)
                w = (k <= n).astype(float).mul(-1) + (k > k.max(axis=1).to_numpy()[:, None] - n).astype(float)
            w = w.div(w.abs().sum(axis=1), axis=0)
            g = (w * pay).sum(axis=1)[sig.notna().sum(axis=1) > 50] * 100
            for c in (0.10, 0.35):
                net, late = g - c, g.index >= "2025-07-01"
                rows.append(dict(row="B-2150", test=f"basket open gap {name}, {'all stocks' if not n else f'{n} + {n}'}", n=len(g), avg_gross=round(g.mean(), 4), pf_gross=pf(g), cost=c,
                                 avg_net=round(net.mean(), 4), pf_net=pf(net), pf20_to_2023=pf(net[~late]), pf20_from_2024=pf(net[late])))


def carry(fut, C, liquid):
    S = {k: pd.DataFrame({s: g.set_index("date")[k] for s, g in fut.items() if s in C}).reindex(C.index) for k in ("s1", "s2", "s3")}
    E = {k: pd.DataFrame({s: g.set_index("date")[k] for s, g in fut.items() if s in C}).reindex(C.index) for k in ("e1", "e2", "e3")}
    days = lambda a, b: (E[b] - E[a]).apply(lambda x: x.dt.days)  # noqa: E731
    near = np.log(S["s1"] / S["s2"]) * 365 / days("e1", "e2")
    far = np.log(S["s1"] / S["s3"]) * 365 / days("e1", "e3")
    first = [g[0] for _, g in pd.Series(C.index, C.index).groupby(C.index.to_period("M"))]
    fw = lambda h: C.shift(-1 - h) / C.shift(-1) - 1  # noqa: E731
    for name, gam in (("near-next", near), ("near-far", far), ("near-next, 10-day median", near.rolling(10, min_periods=5).median())):
        for h in (5, 20):
            for n in (5, 10, 20):
                long_, short_, both = [], [], []
                for d in first:
                    x = gam.loc[d].where(liquid.loc[d]).dropna()
                    x = x[x.abs() < 1.0]
                    if len(x) < 60:
                        continue
                    f = fw(h).loc[d]
                    x = x.sort_values()
                    up, dn = f[x.index[-n:]].dropna(), f[x.index[:n]].dropna()
                    long_ += [(d, 100 * v, h) for v in up]
                    short_ += [(d, -100 * v, h) for v in dn]
                    both.append((d, 100 * (up.mean() - dn.mean()), h))
                for side, t in (("buy the highest", long_), ("short the lowest", short_), ("both, one trade a month", both)):
                    note("B-2151", f"roll return {name}, {side} {n}, {h} days", t)
    return near


def calendar(fut, C, near):
    vol = pd.DataFrame({s: g.set_index("date").vol for s, g in fut.items() if s in C}).reindex(C.index)
    use = list(vol.median().sort_values(ascending=False).index[:30])
    for s_set, label in ((["NIFTY", "BANKNIFTY"], "index"), (use, "30 most traded stocks")):
        for look, zin in itertools.product((5, 10, 20), (1.0, 2.0)):
            trades = []
            for s in s_set:
                g = fut[s].reset_index(drop=True)
                sp = np.log(g.s1 / g.s2)
                gam = sp * 365 / (g.e2 - g.e1).dt.days
                z = ((gam - gam.rolling(look).mean()) / gam.rolling(look).std()).to_numpy()
                same = (g.e1 == g.e1.shift(-1)).to_numpy()
                thick, left, sp = (g.v2 >= 200).to_numpy(), (g.e1 - g.date).dt.days.to_numpy(), sp.to_numpy()
                i = look
                while i < len(g) - 3:
                    if np.isfinite(z[i]) and abs(z[i]) >= zin and thick[i] and left[i] > 10 and same[i]:
                        pos, e, j = -np.sign(z[i]), i + 1, i + 1  # traded at the next settlement
                        while j < len(g) - 1 and same[j] and left[j] > 10 and j - e < 3 * look and np.isfinite(z[j]) and pos * z[j] < 0:
                            j += 1
                        if j > e:
                            trades.append((g.date[e], 100 * pos * (sp[j] - sp[e]), j - e))
                        i = j
                    i += 1
            note("B-2152", f"calendar spread {label}, look{look} in{zin:g}sd (a cost of two legs applies)", trades)


def gap(fut):
    vix = mh.load("idx1d", ["^INDIAVIX"], "2020-06-01").set_index("ts").c
    for s in ("NIFTY", "BANKNIFTY"):
        g = fut[s].reset_index(drop=True)
        sd = g.c.pct_change().rolling(90).std().shift()
        v = vix.reindex(g.date).ffill().shift().to_numpy()
        atr = ((g.h - g.l).rolling(14).mean() / g.c).shift().to_numpy()
        ph, pl = g.h.shift(), g.l.shift()
        up, dn = (g.o > ph * (1 + 0.1 * sd)) & ~g.bad, (g.o < pl * (1 - 0.1 * sd)) & ~g.bad
        r = (g.c / g.o - 1).to_numpy()
        for side, w, worst in ((1, up, (g.l / g.o - 1).to_numpy()), (-1, dn, -(g.h / g.o - 1).to_numpy())):
            for k in (0, 0.25, 0.5, 1.0):
                for vn, vm in (("all", np.ones(len(g), bool)), ("VIX under 15", v < 15), ("VIX 15 to 20", (v >= 15) & (v < 20)), ("VIX 20 or more", v >= 20)):
                    m = (w.to_numpy() & vm) if vn != "all" or True else w
                    x = side * r
                    if k:
                        x = np.where(worst <= -k * atr, -k * atr, x)
                    note("B-2153", f"gap momentum {s} {'long' if side == 1 else 'short'}, stop {k or 'none'} ATR, {vn}", [(g.date[i], 100 * x[i], 1) for i in np.flatnonzero(m) if np.isfinite(x[i])])


def premium(fut):
    spot = mh.load("idx1d", ["^NSEI", "^NSEBANK"], "2020-10-01")
    for s, sy in (("NIFTY", "^NSEI"), ("BANKNIFTY", "^NSEBANK"), ("both", None)):
        got = {k: [] for k in ("all", "Jan to Apr", "May to Aug (dividend months)", "Sep to Dec", "first signal in 10 days", "price control")}
        for s1, sy1 in (("NIFTY", "^NSEI"), ("BANKNIFTY", "^NSEBANK")):
            if s not in (s1, "both"):
                continue
            g = fut[s1].reset_index(drop=True)
            px = spot[spot.sym == sy1].set_index("ts").c.reindex(g.date).to_numpy()
            dte = (g.e1 - g.date).dt.days
            p = pd.Series(g.raw.to_numpy() / px - 1) - 0.065 * dte / 365
            z = ((p - p.rolling(60).mean().shift()) / p.rolling(60).std().shift()).to_numpy()
            ret5 = g.c.pct_change()
            ctl = (ret5 <= ret5.rolling(60).quantile(0.03).shift()).to_numpy()
            tr = np.maximum(g.h - g.l, np.maximum((g.h - g.c.shift()).abs(), (g.l - g.c.shift()).abs())).rolling(14).mean().to_numpy()
            o, h, lo, c = (g[k].to_numpy() for k in "ohlc")
            for name, sig in (("z", z <= -2), ("price control", ctl)):
                busy, last = -1, -99
                for i in np.flatnonzero(sig):
                    if i <= busy or i + 2 >= len(g):
                        continue
                    e, stop, j = o[i + 1], o[i + 1] - 1.5 * tr[i], i + 1
                    best = e
                    while True:
                        if lo[j] <= stop:
                            x = min(stop, o[j])
                            break
                        best = max(best, c[j])
                        stop = max(stop, best - 1.5 * tr[i])
                        if j - i >= 20 or j == len(g) - 1:
                            x = c[j]
                            break
                        j += 1
                    t = (g.date[i], 100 * (x / e - 1), j - i)
                    busy = j
                    if name != "z":
                        got[name].append(t)
                        continue
                    got["all"].append(t)
                    got["Jan to Apr" if t[0].month <= 4 else "May to Aug (dividend months)" if t[0].month <= 8 else "Sep to Dec"].append(t)
                    if i - last > 10:
                        got["first signal in 10 days"].append(t)
                    last = i
        for k, t in got.items():
            note("B-2166", f"index future premium 2 sd under its 60-day norm, long, 1.5 ATR trail, 20 days: {s}, {k}", t)


def main(pkl, out):
    fut = pickle.load(open(pkl, "rb"))
    idx = {s for s in fut if "NIFTY" in s}
    C, O, V = (pd.DataFrame({s: g.set_index("date")[k] for s, g in fut.items() if s not in idx}).sort_index() for k in ("c", "o", "vol"))
    liquid = V.rolling(20, min_periods=10).median() > 0  # traded on most days (the lot size is in the store only from mid-2024)
    m = json.load(open("docs/sector_map.json"))["map"]
    ind = {}
    for s in C:
        ind.setdefault((m.get(s + ".NS") or {}).get("industry"), []).append(s)
    same = [p for k, v in ind.items() if k for p in itertools.combinations(sorted(v), 2)]
    grp = [p for g in GROUPS for p in itertools.combinations([s for s in g.split() if s in C], 2)]
    basket(O, C, liquid)
    basket_first_hour(list(C))
    near = carry(fut, C, liquid)
    calendar(fut, C, near)
    gap(fut)
    premium(fut)
    pairs(fut, C, same, "B-2149", f"{len(same)} same-industry pairs")
    pairs(fut, C, grp, "B-2161", f"{len(grp)} same-group pairs")
    pd.DataFrame(rows).to_csv(out, index=False)


if __name__ == "__main__":
    main(*sys.argv[1:3])
