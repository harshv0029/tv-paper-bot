"""B-2078 / B-2194: the expiry condor and iron fly of View 7 on the exchange's own daily option prices (NIFTY, BANKNIFTY, 2021 to 2026), and
debit against credit spreads in the direction of the day. The 1.66 median of the earlier test rested on premiums worked out from VIX.
Condor / fly: on the last day or the session before, sell call and put `off` away from the money at their opening price, buy the wings
`wing` strikes further out; out at the close of the same day, or, sold the day before, at the last day's close as well. A leg that did not
trade that day = no trade. First and last prices of the legs are not taken at the same second. No stop inside the day can be seen in daily
prices, so the result is "held"; `worst` = the share of days on which the index touched a sold strike.
Result in % of the wing width (points between sold and bought strike). Not in % of the most it can lose: with first prices a few minutes apart
that number can come out near zero, and one such day then counts for 700 days. `synced` = only days on which call minus put at every strike used
agrees with the index within 0.15% (the first prices belong together). Cost 0.8% of the premium of all legs. VIX = close of the day before.
usage: python3 docs/research/condors_on_real_quotes_20261224.py option_cache.pkl out.csv   (cache made by index_options_20261223.py)"""
import itertools
import os
import sys

import numpy as np
import pandas as pd

sys.path[:0] = [os.getcwd()]
import market_history as mh  # noqa: E402

COST, MIN_VOL = .008, 50


def pf(x):
    x = np.asarray(x, float)
    loss = -x[x < 0].sum()
    return round(float(x[x > 0].sum() / loss), 3) if loss > 0 else np.nan


def trades(d, ix, vix):
    rows = []
    for sym, g in d.groupby("sym"):
        s = ix[sym]
        exps = np.array(sorted(g.exp.unique()))
        cal = list(s.index)
        pos = {t: i for i, t in enumerate(cal)}
        g = g[(g.o > 0) & (g.vol >= MIN_VOL)]
        book = {k: x.set_index(["strike", "cp"])[["o", "c"]] for k, x in g.groupby(["date", "exp"])}
        for e in exps:
            e = pd.Timestamp(e)
            if e not in pos or pos[e] == 0:
                continue
            for dte in (0, 1):
                t = cal[pos[e] - dte]
                b, last = book.get((t, e)), book.get((e, e))
                if b is None or last is None:
                    continue
                b = b[~b.index.duplicated()]
                last = last[~last.index.duplicated()]
                K = np.array(sorted(set(b.index.get_level_values(0))))
                if len(K) < 12:
                    continue
                S, step = s.o[t], float(np.median(np.diff(K)))
                step = pd.Series(np.diff(K)).mode()[0]
                atm = K[np.abs(K - S).argmin()]
                for off, wing in itertools.product((0, .005, .01, .015), (2, 3, 4, 6)):
                    n = max(round(S * off / step), 0)
                    legs = [(atm + n * step, "C", -1), (atm - n * step, "P", -1), (atm + (n + wing) * step, "C", 1), (atm - (n + wing) * step, "P", 1)]
                    if any((k, c) not in b.index for k, c, _ in legs):
                        continue
                    o = np.array([b.o[(k, c)] for k, c, _ in legs])
                    w = np.array([x for _, _, x in legs])
                    credit = -(w * o).sum()
                    risk = wing * step - credit
                    if credit <= 0 or risk <= 0:
                        continue
                    sync = all((k, x) in b.index for k, _, _ in legs for x in "CP") and all(abs(b.o[(k, "C")] - b.o[(k, "P")] - (S - k)) <= .0015 * S for k, _, _ in legs)
                    end = s.c[e]
                    val = np.array([max(0., end - k) if c == "C" else max(0., k - end) for k, c, _ in legs])
                    outs = {"expiry": val}
                    if dte and all((k, c) in b.index for k, c, _ in legs):
                        outs["sameday"] = np.array([b.c[(k, c)] for k, c, _ in legs])
                    for ex, v in outs.items():
                        days = [t] if ex == "sameday" or not dte else [t, e]
                        touch = max(s.h[x] for x in days) >= legs[0][0] or min(s.l[x] for x in days) <= legs[1][0]
                        gross = credit + (w * v).sum()
                        rows.append((sym, dte, off, wing, ex, t, vix.get(t, np.nan), credit, risk, COST * o.sum(), (gross - COST * o.sum()) / (wing * step) * 100, touch, COST * o.sum() / risk, sync))
    return pd.DataFrame(rows, columns="sym dte off wing exit day vix credit risk cost net touched cost_share synced".split())


def main(cache, out):
    d = pd.read_pickle(cache)
    q = mh.load("idx1d", ["^NSEI", "^NSEBANK", "^INDIAVIX"], "2020-12-01", None)
    q = {s: g.set_index("ts").sort_index() for s, g in q.groupby("sym")}
    ix = {"NIFTY": q["^NSEI"], "BANKNIFTY": q["^NSEBANK"]}
    v = q["^INDIAVIX"].c
    v = v.reindex(ix["NIFTY"].index).ffill().shift()
    T = trades(d, ix, v)
    T["band"] = np.where(T.vix < 13, "under 13", np.where(T.vix < 18, "13 to 18", "over 18"))
    R = []
    for key, g in T.groupby(["sym", "dte", "off", "wing", "exit"]):
        for band, x in [("any", g), ("any, synced", g[g.synced]), *g.groupby("band")]:
            if not len(x):
                continue
            late = x.day >= "2024-01-01"
            R.append((*key, band, len(x), pf(x.net), pf(x.net[~late]), pf(x.net[late]), round(x.net.mean(), 2), round((x.net > 0).mean() * 100, 1), round(x.net.min(), 1),
                      round(x.touched.mean() * 100, 1), round(x.cost_share.median(), 3), round((x.cost_share <= .05).mean() * 100, 1), int(late.sum())))
    R = pd.DataFrame(R, columns="sym dte off wing exit vix_band n pfnet to_2023 from_2024 avg_pct win_pct worst_pct touched_pct cost_share_median passes_5pct n_from_2024".split())
    R.to_csv(out, index=False)
    ok = R[R.n >= 30]
    print(len(T.day.unique()), "days", T.day.min().date(), T.day.max().date(), "| cells with 30+", len(ok), "above 1:", (ok.pfnet > 1).sum(), "median", ok.pfnet.median(), "| both halves", ((ok.to_2023 > 1) & (ok.from_2024 > 1)).sum())
    a = ok[ok.vix_band == "any"]
    print(a.groupby(["sym", "dte", "exit", "off"]).agg(cells=("n", "size"), n=("n", "median"), pf=("pfnet", "median"), early=("to_2023", "median"), late=("from_2024", "median"), touched=("touched_pct", "median"), cost=("cost_share_median", "median")).round(3).to_string())
    y = ok[ok.vix_band == "any, synced"]
    print(y.groupby(["sym", "dte", "exit", "off"]).agg(cells=("n", "size"), n=("n", "median"), pf=("pfnet", "median"), early=("to_2023", "median"), late=("from_2024", "median"), worst=("worst_pct", "min")).round(3).to_string())
    print(ok.groupby("vix_band").pfnet.median().to_dict())


if __name__ == "__main__":
    main(*sys.argv[1:3])
