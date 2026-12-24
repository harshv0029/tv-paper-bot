"""B-2159 iron condors sold only when implied volatility is rich, and B-1958 does the VIX level say when bought index options pay?
Daily NSE option prices from the store (NIFTY, BANKNIFTY, 2021-2026). usage: python3 docs/research/index_options_20261223.py cache.pkl out.csv
Condor: at a close, 4 or more days before expiry: sell the call and put nearest to d x (expected move to expiry) from spot, buy the wings w
strikes further out; prices are closing prices of contracts that traded that day (100+ contracts for each leg, else no trade).
Cost: 0.8% of the premium traded, in and out, for all four legs. Result in % of the most it can lose (wing width less credit).
Bought options: at-the-money call and put of the nearest expiry with 1 or more days left, bought at the open, sold at the close, 0.8% cost."""
import itertools
import os
import sys

import numpy as np
import pandas as pd

sys.path[:0] = [os.getcwd()]
import market_history as mh  # noqa: E402

rows = []


def pf(x):
    x = np.asarray(x, float)
    loss = -x[x < 0].sum()
    return round(float(x[x > 0].sum() / loss), 3) if loss > 0 else np.nan


def data(path):
    if os.path.exists(path):
        return pd.read_pickle(path)
    out = []
    for y in range(2021, 2027):
        d = mh.load("fno_nse", ["NIFTY", "BANKNIFTY"], f"{y}-01-01", f"{y}-12-31")
        out.append(d[(d.typ == "IDO") & (d.vol > 0)][["date", "sym", "exp", "strike", "cp", "o", "h", "l", "c", "settle", "vol", "oi"]])
    d = pd.concat(out)
    d["date"], d["exp"] = pd.to_datetime(d.date), pd.to_datetime(d.exp)
    d["cp"] = d.cp.str[0]
    d.to_pickle(path)
    return d


def note(row, name, day, net):
    net, day = np.asarray(net, float), pd.DatetimeIndex(day)
    if len(net) < 20:
        rows.append(dict(row=row, test=name, n=len(net)))
        return
    late = day >= "2024-01-01"
    rows.append(dict(row=row, test=name, n=len(net), win=round(100 * (net > 0).mean(), 1), avg=round(net.mean(), 3), worst=round(net.min(), 1), pfnet=pf(net),
                     to_2023=pf(net[~late]), from_2024=pf(net[late])))


def condors(d, spot):
    for sym, g in d.groupby("sym"):
        s = spot[sym]
        rv = np.log(s).diff().rolling(20).std() * np.sqrt(252)
        px = {k: x.set_index(["exp", "strike", "cp"])[["c", "vol"]].rename(columns={"c": "settle"}) for k, x in g.groupby("date")}
        days = sorted(px)
        trades = []
        for i, t in enumerate(days):
            if t not in s.index or not np.isfinite(rv.get(t, np.nan)):
                continue
            S, book = s[t], px[t]
            book = book[~book.index.duplicated()]
            exps = [e for e in sorted(set(book.index.get_level_values(0))) if (e - t).days >= 4]
            pick = {}
            if exps and (exps[0] - t).days <= 10:
                pick["weekly"] = exps[0]
            month = [e for e in exps if 18 <= (e - t).days <= 40]
            if month:
                pick["monthly"] = month[-1]
            for kind, e in pick.items():
                b = book.loc[e]
                T = (e - t).days / 365
                K = np.array(sorted(set(b.index.get_level_values(0))))
                atm = K[np.abs(K - S).argmin()]
                try:
                    st = b.settle[(atm, "C")] + b.settle[(atm, "P")]
                except KeyError:
                    continue
                iv = st / S / (0.8 * np.sqrt(T))
                for dist, wing in itertools.product((0.75, 1.0, 1.5), (0.01, 0.02)):
                    up, dn = K[np.abs(K - (S + dist * st)).argmin()], K[np.abs(K - (S - dist * st)).argmin()]
                    uw, dw = K[np.abs(K - (up + wing * S)).argmin()], K[np.abs(K - (dn - wing * S)).argmin()]
                    legs = [(up, "C", 1), (dn, "P", 1), (uw, "C", -1), (dw, "P", -1)]
                    if uw <= up or dw >= dn or any((k, c) not in b.index or b.vol[(k, c)] < 100 for k, c, _ in legs):
                        continue
                    cr = sum(w * b.settle[(k, c)] for k, c, w in legs)
                    risk = max(uw - up, dn - dw) - cr
                    if cr <= 0 or risk <= 0:
                        continue
                    gross_in = sum(b.settle[(k, c)] for k, c, _ in legs)
                    path = []
                    for j in range(i + 1, len(days)):
                        u = days[j]
                        if u > e:
                            break
                        q = px[u]
                        if u == e:  # on the last day the file's settlement is the index itself: use what the option is worth
                            val = [max(0.0, (s[u] - k) if c == "C" else (k - s[u])) for k, c, _ in legs]
                            path.append((sum(w * v for v, (_, _, w) in zip(val, legs)), sum(val), u))
                            break
                        try:
                            val = [q.settle.loc[(e, k, c)] for k, c, _ in legs]
                            val = [float(v if np.isscalar(v) else v.iloc[0]) for v in val]
                        except KeyError:
                            if u != e and j + 1 < len(days) and days[j + 1] <= e:
                                continue
                            su = s.get(u, np.nan)
                            val = [max(0.0, (su - k) if c == "C" else (k - su)) for k, c, _ in legs]
                        path.append((sum(w * v for v, (_, _, w) in zip(val, legs)), sum(val), u))
                    if not path:
                        continue
                    trades.append((t, kind, dist, wing, iv / rv[t], cr, risk, gross_in, path))
        T = trades
        for kind, dist, wing in itertools.product(("weekly", "monthly"), (0.75, 1.0, 1.5), (0.01, 0.02)):
            sel = [x for x in T if x[1:4] == (kind, dist, wing)]
            for ex in ("expiry", "half credit", "loss 1x credit", "half credit or loss 1x", "5 days"):
                for rich in (0.0, 1.0, 1.2, 1.5):
                    days_, net, busy = [], [], pd.Timestamp("2000-01-01")
                    for t, _, _, _, ratio, cr, risk, gin, path in sel:
                        if ratio < rich or t <= busy:
                            continue
                        for n, (val, gout, u) in enumerate(path):
                            stop = (("half" in ex and val <= 0.5 * cr) or ("loss" in ex and val >= 2 * cr) or (ex == "5 days" and n == 4) or n == len(path) - 1)
                            if stop:
                                break
                        net.append(100 * (cr - val - 0.004 * (gin + gout)) / risk)
                        days_.append(t)
                        busy = u
                    note("B-2159", f"{sym} {kind} condor, short strikes {dist} x expected move, wings {wing:.0%}, exit {ex}, implied / realised {'any' if not rich else f'{rich} or more'}", days_, net)


def bought(d, spot, opn, vix):
    v = vix.shift(1)
    rank = vix.rolling(250, min_periods=120).rank(pct=True).shift(1)
    for sym, g in d.groupby("sym"):
        g = g[(g.exp - g.date).dt.days >= 1]
        g = g[g.exp == g.groupby("date").exp.transform("min")]
        o = opn[sym]
        g = g[g.date.isin(o.index) & (g.o > 0)]
        g = g.assign(gap=(g.strike - o.reindex(g.date).to_numpy()).abs())
        a = g.sort_values("gap").groupby(["date", "cp"]).first().reset_index()
        a["net"] = 100 * (a.c / a.o - 1) - 0.8
        p = spot[sym].shift(1)
        a["up"] = (o.reindex(a.date).to_numpy() > p.reindex(a.date).to_numpy())
        a["v"], a["r"] = v.reindex(a.date).to_numpy(), rank.reindex(a.date).to_numpy()
        with_gap = a[(a.cp == "C") == a.up]
        for name, x in (("call and put alike", a), ("the side of the opening gap", with_gap)):
            for lab, m in [("every day", x.v > 0)] + [(f"VIX {lo} to {hi}", (x.v >= lo) & (x.v < hi)) for lo, hi in ((0, 12), (12, 14), (14, 17), (17, 20), (20, 25), (25, 99))] + \
                    [(f"VIX in its {q} fifth of the year", (x.r > (i / 5)) & (x.r <= (i + 1) / 5)) for i, q in enumerate(("lowest", "second", "middle", "fourth", "highest"))]:
                note("B-1958", f"{sym} at-the-money option bought at the open, {name}, {lab}", x.date[m], x.net[m])


def main(cache, out):
    d = data(cache)
    q = mh.load("idx1d", ["^NSEI", "^NSEBANK", "^INDIAVIX"], "2020-01-01")
    m = {"^NSEI": "NIFTY", "^NSEBANK": "BANKNIFTY"}
    spot = {m[s]: g.set_index("ts").c.sort_index() for s, g in q.groupby("sym") if s in m}
    opn = {m[s]: g.set_index("ts").o.sort_index() for s, g in q.groupby("sym") if s in m}
    bought(d, spot, opn, q[q.sym == "^INDIAVIX"].set_index("ts").c.sort_index())
    pd.DataFrame(rows).to_csv(out, index=False)
    condors(d, spot)
    pd.DataFrame(rows).to_csv(out, index=False)


if __name__ == "__main__":
    main(*sys.argv[1:3])
