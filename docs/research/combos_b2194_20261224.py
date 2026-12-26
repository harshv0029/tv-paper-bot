"""B-2194: new combinations for Views 5 (news), 8 (stock futures) and 9 (index future + bought option). The list below was fixed
before the first run (24-Dec-2026); every cell is kept, pass or fail.

A combination = an entry of one family x a filter of another x the bot's 55 stop / exit pairs (5 ATR stops x 11 exits, stop from the
entry bar, next-open entry, one trade per symbol at a time). A combination is judged on the MEDIAN of its 55 cells, in both halves,
never on its best cell, and against the same entry without the filter and against buying (selling) on ordinary days.

  fut    stock futures 2021-2026 (futures_series_20261223), long and short, hold 20 days, cost 0.10% and 0.35%
  news   shares of the full NSE list 2016-2026: a big day (volume 3x normal and a move of 2 ATR) stands in for news, because no dated
         news archive exists; long only (cash shorts cannot be kept overnight), hold 3 days as View 5, cost 0.80%
  hedge  NIFTY / BANKNIFTY future + one bought option at the exchange's end-of-day prices 2021-2026 against the bare future
usage: python3 docs/research/combos_b2194_20261224.py fut|news|hedge out.json   (FUT_PKL, STORE_BARS)
Ideas: oi_washout, fno_oi_brk, roll return, zigzag, RSI 14 and capitulation from this repo's own results; trend filter and slow
diffusion of news: Krishnan and Rangan, NSE-IGIDR WP4 2014-15 (drift after Indian earnings news); stops on futures signals: Fan and
Zhang (AUT, trailing against fixed stops on commodity factors)."""
import json
import os
import pickle
import sys

import numpy as np
import pandas as pd

sys.path[:0] = [os.getcwd(), os.path.join(os.getcwd(), "scripts"), os.path.join(os.getcwd(), "docs", "research")]
import futures_ideas_20261223 as F  # noqa: E402
import idea_replay as I  # noqa: E402
import run_on_store as ROS  # noqa: E402
import store_replay as R  # noqa: E402
import unwired_rules as U  # noqa: E402
from fut_combos import entries_filters, lagged, market as market_state, roll  # noqa: E402

FUT_ENTRIES = ("washout", "brk55oi", "zigzag10", "rsi20", "brk20", "flush4", "roll10")
FUT_FILTERS = ("none", "vixhi20", "vixlo14", "mktup", "mktdn", "oidn5", "oiup5", "rolltop", "rollbot", "rsstrong", "rsweak")
KNOWN = {("washout", "oidn5"), ("washout", "oiup5"), ("brk55oi", "oidn5"), ("brk55oi", "oiup5"), ("zigzag10", "vixhi20"), ("roll10", "rolltop"), ("roll10", "rollbot")}
NEWS_FILTERS = ("none", "mktup", "mktdn", "vixlo14", "vixhi20", "above200", "below200", "gapped", "nogap", "rsstrong", "rsweak", "closehigh", "nearhigh52")
HEDGES = ("none", "atm", "otm2", "otm5")


def market(dates):
    return market_state(dates, *(ROS.bars(s, "idx1d")["Close"] for s in ("^NSEI", "^INDIAVIX")))


def add(sigs, key, x, s, way):
    i = np.flatnonzero(s)
    i = i[(i > 60) & (i < x.n - 2)]
    if len(i):
        sigs.setdefault(key, []).append((x.base + i, np.full(len(i), way)))


def verdicts(rows):
    """Per combination and side: median cell, halves, trades, return per day; `pass` = the rule fixed in the module text."""
    by = {}
    for r in rows:
        p = r["tag"].split("__")
        by.setdefault((p[0], p[1].removesuffix("_mr"), p[2]), []).append(r)
    med = lambda rs, *k: float(np.median([v for v in (dig(r["metrics"], k) for r in rs) if v is not None] or [np.nan]))  # noqa: E731

    def dig(m, k):
        for q in k:
            m = m.get(q) if m else None
        return m
    out = {}
    for k, rs in by.items():
        best = max(rs, key=lambda r: r["metrics"]["pfnet"] or 0)
        out["|".join(k)] = {"cells": len(rs), "median_pfnet": round(med(rs, "pfnet"), 3), "early": round(med(rs, "is", "pfnet"), 3), "late": round(med(rs, "oos", "pfnet"), 3),
                            "median_trades": int(med(rs, "n")), "median_ret_per_day": round(med(rs, "ret_per_day_pct"), 4), "median_avg_net": round(med(rs, "avg_net_pct"), 3),
                            "cells_above_1": sum((r["metrics"]["pfnet"] or 0) > 1 for r in rs), "best": [best["tag"], best["metrics"]["pfnet"], best["metrics"]["n"], best["metrics"]["ret_per_day_pct"]]}
    for k, v in out.items():
        fam, flt, side = k.split("|")
        plain, ctl = out.get(f"{fam}|none|{side}", {}), out.get(f"control|none|{side}", {})
        v["over_plain"] = round(v["median_pfnet"] - plain.get("median_pfnet", np.nan), 3)
        v["over_control"] = round(v["median_pfnet"] - ctl.get("median_pfnet", np.nan), 3)
        v["pass"] = bool(v["median_pfnet"] > 1 and v["early"] > 1 and v["late"] > 1 and v["median_trades"] >= 100 and v["over_control"] > 0)
    return out


def fut(out):
    ser = {s: g for s, g in pickle.load(open(os.environ["FUT_PKL"], "rb")).items() if s not in F.INDEX}
    b, xs = F.joined(ser)
    sigs = {}
    for q, (x, e, f) in enumerate(entries_filters(xs, market)):
        for name, pair in e.items():
            for flt, ok in f.items():
                if (name, flt) in KNOWN:
                    continue
                for s, a, way in zip(pair, ok, (1, -1)):
                    add(sigs, (name, flt, "fb2194"), x, s & a, way)
        every = np.arange(x.n) % 10 == q % 10
        for way in (1, -1):
            add(sigs, ("control", "none", "fb2194"), x, every, way)
    runs = {}
    for cost in (0.10, 0.35):
        rows = R.summary(I.score_all(b, sigs, "1d", 20, cost=cost, say=lambda *a, **k: None), "1d")
        runs[f"{cost:.2f}"] = {"raw": rows, "verdicts": verdicts(rows), "rows": [[r["tag"], r["metrics"]["n"], r["metrics"]["pfnet"], r["metrics"]["pfgross"], r["metrics"]["win_pct"], r["metrics"]["avg_net_pct"],
                                                                      r["metrics"]["avg_held_bars"], r["metrics"]["ret_per_day_pct"], r["metrics"]["is"]["pfnet"], r["metrics"]["oos"]["pfnet"]] for r in rows]}
    json.dump({"raw": {f"stock_{c}": r.pop("raw") for c, r in runs.items()}, "what": "stock futures", "symbols": len(xs), "from": "2021-01", "oos_from": "2024-01-01", "runs": runs}, open(out, "w"))


@np.errstate(all="ignore")
def news(out):
    from types import SimpleNamespace

    import main as m
    part, base, xs, q = {}, 0, [], 0
    for s in sorted(set(m._load_nse_universe_from_file())):             # the full NSE list (user 23-Dec-2026)
        g = ROS.bars(s, "1d")
        if g is None or len(g) < 300:
            continue
        g = g.dropna()
        x = SimpleNamespace(**{k: g[c].to_numpy(float) for k, c in zip("ohlcv", ("Open", "High", "Low", "Close", "Volume"))}, n=len(g), base=base, sym=s, date=g.index)
        x.atr = U.atr14(x.h, x.l, x.c)
        bad = np.r_[False, np.abs(x.c[1:] / x.c[:-1] - 1) > 0.35] | (x.o <= 0)
        zz = np.zeros(x.n, bool)
        for k, v in {**{k: getattr(x, k) for k in "ohlc"}, "atr": x.atr, "bad": bad, "tv": np.full(x.n, 99.0), "year": g.index.year, "late": g.index >= "2022-01-01", "end": np.full(x.n, base + x.n - 1),
                     "start": np.full(x.n, base), "sym": np.full(x.n, q), "eod": zz, "xl": zz, "xs": zz}.items():
            part.setdefault(k, []).append(np.asarray(v))
        base, q = base + x.n, q + 1
        xs.append(x)
    b = {k: np.concatenate(v) for k, v in part.items()}
    b.update({"n" + k: -b[k] for k in "ohlc"})
    mom = pd.DataFrame({x.sym: pd.Series(x.c / lagged(x.c, 60), x.date) for x in xs}).sort_index().rank(axis=1, pct=True)
    sigs = {}
    for j, x in enumerate(xs):
        pc, pa, va = lagged(x.c, 1), lagged(x.atr, 1), lagged(roll(x.v, 20, "mean"), 1)
        shock = x.v >= 3 * va
        up, vix = market(x.date)
        s200, r = roll(x.c, 200, "mean"), mom[x.sym].reindex(x.date).to_numpy()
        gap = np.abs(x.o - pc) >= 0.5 * pa
        loc = np.where(x.h > x.l, (x.c - x.l) / (x.h - x.l), 0.5)
        f = {"none": np.ones(x.n, bool), "mktup": up == 1, "mktdn": up == 0, "vixlo14": vix < 14, "vixhi20": vix >= 20, "above200": x.c > s200, "below200": x.c < s200, "gapped": gap, "nogap": ~gap,
             "rsstrong": r >= 0.67, "rsweak": r <= 0.33, "closehigh": loc >= 0.8, "nearhigh52": x.c >= 0.95 * roll(x.h, 250, "max")}
        for name, s in (("goodnews", shock & (x.c - pc >= 2 * pa)), ("badnews", shock & (pc - x.c >= 2 * pa))):       # badnews = buy the fall
            for flt, ok in f.items():
                add(sigs, (name, flt, "eb2194"), x, s & ok, 1)
        add(sigs, ("control", "none", "eb2194"), x, np.arange(x.n) % 10 == j % 10, 1)
    runs = {}
    for hold in (3, 10):
        rows = R.summary(I.score_all(b, sigs, "1d", hold, cost=0.8, say=lambda *a, **k: None), "1d")
        runs[f"hold{hold}"] = {"raw": rows, "verdicts": verdicts(rows), "rows": [[r["tag"], r["metrics"]["n"], r["metrics"]["pfnet"], r["metrics"]["pfgross"], r["metrics"]["win_pct"], r["metrics"]["avg_net_pct"],
                                                                      r["metrics"]["avg_held_bars"], r["metrics"]["ret_per_day_pct"], r["metrics"]["is"]["pfnet"], r["metrics"]["oos"]["pfnet"]] for r in rows]}
    json.dump({"meta": {"universe": "full", "stocks_with_data": len(xs), "cost": 0.8, "start": "2016-01", "end": "2026-12-21", "oos_from": "2022-01-01"},
               "raw": [r for q in runs.values() for r in q.pop("raw")], "what": "share news proxy", "symbols": len(xs), "from": "2016-01", "oos_from": "2022-01-01", "cost": 0.8, "runs": runs}, open(out, "w"))


HEDGE_ENTRIES, HEDGE_FILTERS = ("washout", "brk20", "flush4", "rsi20", "zigzag10"), ("none", "vixhi20", "vixlo14", "mktup", "mktdn")
OTM = {"none": None, "atm": 0.0, "otm2": 0.02, "otm5": 0.05}


def hedge(out):
    """Both legs open at the close of the day after the signal and close together: at the close of the first day the future closed beyond
    its stop, or after `hold` days. Option = the listed strike nearest to spot x (1 -/+ otm) of the first expiry at least 1.5 x hold
    days away, at its closing price (settlement when it did not trade). Return = both legs' rupees over the future's value."""
    import fno_futhedge as H
    import market_history as mh
    ser = {s: g for s, g in pickle.load(open(os.environ["FUT_PKL"], "rb")).items() if s in ("NIFTY", "BANKNIFTY")}
    _b, xs = F.joined(ser)
    parts = []
    for y in range(2021, 2027):
        d = mh.load("fno_nse", ["NIFTY", "BANKNIFTY"], f"{y}-01-01", f"{y}-12-31")
        d = d[d.typ == "IDO"][["date", "sym", "exp", "strike", "cp", "c", "settle", "vol"]].copy()
        d["px"] = np.where((d.vol > 0) & (d.c > 0), d.c, d.settle)
        parts.append(d[["date", "sym", "exp", "strike", "cp", "px"]])
    o = pd.concat(parts)
    o["date"], o["exp"], o["cp"] = pd.to_datetime(o.date), pd.to_datetime(o.exp), o.cp.astype(str).str.upper().str[:1]
    chains = {k: g for k, g in o.groupby(["sym", "date"])}
    price = o.set_index(["sym", "date", "exp", "strike", "cp"]).px
    price = price[~price.index.duplicated()].to_dict()
    exp_of = {k: np.sort(g.exp.unique()) for k, g in chains.items()}
    rows = []
    for x, e, f in entries_filters(xs, market):
        day, raw = pd.DatetimeIndex(x.g.date), x.g.raw.to_numpy(float)
        for hold in (3, 5, 10, 20):
            for name in HEDGE_ENTRIES:
                for side, sg in ((1, e[name][0]), (-1, e[name][1])):
                    for k in (1.0, 1.5, 2.5, 4.0):
                        busy = -1
                        for i in np.flatnonzero(sg):
                            q = i + 1
                            if i <= busy or i < 60 or q + hold >= x.n:
                                continue
                            stop = x.c[q] - side * k * x.atr[i]
                            z = next((j for j in range(q + 1, q + hold + 1) if (x.c[j] - stop) * side <= 0), q + hold)
                            busy = z
                            gross = side * (x.c[z] / x.c[q] - 1)
                            cf = H.round_trip_cost("fut", raw[q] * 100, raw[q] * 100) / (raw[q] * 100)
                            for h, off in OTM.items():
                                r = gross - cf
                                if off is not None:
                                    ex = [v for v in exp_of.get((x.sym, day[q]), []) if (pd.Timestamp(v) - day[q]).days >= 1.5 * hold]
                                    if not ex:
                                        continue
                                    ch = chains[x.sym, day[q]]
                                    cp = "P" if side == 1 else "C"
                                    ch = ch[(ch.exp == ex[0]) & (ch.cp == cp) & (ch.px > 0)]
                                    if not len(ch):
                                        continue
                                    want = raw[q] * (1 - side * off)
                                    st = ch.strike.iloc[(ch.strike - want).abs().argmin()]
                                    p0, p1 = price.get((x.sym, day[q], pd.Timestamp(ex[0]), st, cp)), price.get((x.sym, day[z], pd.Timestamp(ex[0]), st, cp))
                                    if not p0 or p1 is None or not np.isfinite(p1) or abs(st / want - 1) > 0.01:
                                        continue
                                    r += (p1 - p0) / raw[q] - H.round_trip_cost("opt", p0 * 100, p1 * 100) / (raw[q] * 100)
                                for flt in HEDGE_FILTERS:
                                    if f[flt][0 if side == 1 else 1][i]:
                                        rows.append((name, flt, side, h, hold, k, day[q], z - q, r * 100))
    d = pd.DataFrame(rows, columns=["entry", "filter", "side", "hedge", "hold", "k", "day", "held", "net"])
    pf = lambda v: round(float(v[v > 0].sum() / -v[v < 0].sum()), 4) if (v < 0).any() else None  # noqa: E731
    cells, raw, late = [], [], d.day >= "2024-01-01"
    half = lambda v: {"n": len(v), "pfnet": pf(v)}  # noqa: E731
    for key, g in d.groupby(["entry", "filter", "side", "hedge", "hold", "k"]):
        cells.append([*key[:2], "long" if key[2] == 1 else "short", *key[3:], len(g), pf(g.net), pf(g.net[~late[g.index]]), pf(g.net[late[g.index]]), round(float(g.net.mean()), 4), round(float(g.net.mean() / g.held.mean()), 4)])
        raw.append({"tag": f"idx{key[0]}__{key[1]}_{key[3]}__{cells[-1][2]}__1d__atr{str(key[5]).replace('.', 'd')}_exitclose_fb2194_hold{key[4]}__v1",
                    "metrics": {**half(g.net), "pfgross": None, "win_pct": round(100 * float((g.net > 0).mean()), 1), "avg_net_pct": cells[-1][-2], "avg_held_bars": round(float(g.held.mean()), 2),
                                "avg_held_hours": round(float(g.held.mean()) * 6.25, 2), "avg_stop_pct": None, "ret_per_day_pct": cells[-1][-1], "is": half(g.net[~late[g.index]]), "oos": half(g.net[late[g.index]])}})
    c = pd.DataFrame(cells, columns=["entry", "filter", "side", "hedge", "hold", "k", "n", "pf", "early", "late", "avg", "per_day"])
    c = c.astype({x: float for x in ("pf", "early", "late")})
    v = c.groupby(["entry", "filter", "side", "hedge"]).agg(cells=("n", "size"), n=("n", "median"), pf=("pf", "median"), early=("early", "median"), late=("late", "median"), avg=("avg", "median"), per_day=("per_day", "median")).reset_index()
    base = v[v.hedge == "none"].set_index(["entry", "filter", "side"]).pf
    v["bare_future"] = [base.get((r.entry, r.filter, r.side)) for r in v.itertuples()]
    v["pass"] = (v.hedge != "none") & (v.pf > 1) & (v.early > 1) & (v.late > 1) & (v.n >= 30)
    json.dump({"raw": {"index_charges": raw}, "what": "index future + bought option", "symbols": 2, "from": "2021-01", "oos_from": "2024-01-01", "verdicts": json.loads(v.round(4).to_json(orient="records")),
               "cells": json.loads(c.to_json(orient="values"))}, open(out, "w"))
    print(v.sort_values("pf", ascending=False).head(25).round(3).to_string())
    print("hedged combinations", (v.hedge != "none").sum(), "pass", v["pass"].sum(), "| hedged better than bare", int((v[v.hedge != "none"].pf > v[v.hedge != "none"].bare_future).sum()))


if __name__ == "__main__":
    {"fut": fut, "news": news, "hedge": hedge}[sys.argv[1]](sys.argv[2])
