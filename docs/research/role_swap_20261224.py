"""B-835 / B-1583: O'Neil's filters used as the entry trigger instead of as a filter on a pivot break. Fixed before the run.

Trigger = the first bar a filter turns true (false on the 5 bars before): rs80 (12-month return in the top 20% of the list), near52
(close within 5% of the 52-week high), above200 (close over its 200-day mean), golden (50-day mean over the 200-day mean), vol14 (up
day on 1.4 times the 50-day volume), mktturn (NIFTY 50 closes back over its 200-day mean). Shorts mirror every rule.
The old trigger becomes the filter: none = no condition, pivot = a close over the 50-day high in the last 10 bars, rest = all the
other filters are already true. Weekly bars use 52 / 40 / 10 weeks for 250 / 200 / 50 days.
Full NSE list 2016-2026, next open, one position per stock and rule, 5 ATR stops x 11 exits, stop from the entry bar, 0.8% cost.
A rule is judged on the median of its 55 cells in both halves, against the control (every 10th bar).
usage: python3 docs/research/role_swap_20261224.py 1d|1w out.json   (STORE_BARS)"""
import json
import os
import sys
from types import SimpleNamespace

import numpy as np
import pandas as pd

sys.path[:0] = [os.getcwd(), os.path.join(os.getcwd(), "scripts"), os.path.join(os.getcwd(), "docs", "research")]
import idea_replay as I  # noqa: E402
import run_on_store as ROS  # noqa: E402
import store_replay as R  # noqa: E402
import unwired_rules as U  # noqa: E402
from combos_b2194_20261224 import add, verdicts  # noqa: E402
from fut_combos import lagged, roll  # noqa: E402

LEN = {"1d": (250, 200, 50, 50, 40), "1w": (52, 40, 10, 10, 26)}  # year, long mean, short mean, pivot look-back, hold
SPLIT = "2022-01-01"


def turned_on(s, quiet=5):
    """First true bar after `quiet` false ones."""
    s = np.asarray(s, bool)
    before = pd.Series(s).shift(1).rolling(quiet).max().to_numpy()
    return s & (before == 0)


def weekly(g):
    return g.resample("W-FRI").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna(subset=["Open"])


@np.errstate(all="ignore")
def states(x, rank, mkt, tf):
    """{filter: (long state, short state)} and the pivot condition, all known at the close of the bar."""
    yr, slow, fast, piv, _h = LEN[tf]
    ms, mf = roll(x.c, slow, "mean"), roll(x.c, fast, "mean")
    loud = x.v >= 1.4 * lagged(roll(x.v, fast, "mean"), 1)
    pc = lagged(x.c, 1)
    st = {"rs80": (rank >= 0.8, rank <= 0.2), "near52": (x.c >= 0.95 * roll(x.h, yr, "max"), x.c <= 1.05 * roll(x.l, yr, "min")),
          "above200": (x.c > ms, x.c < ms), "golden": (mf > ms, mf < ms), "vol14": (loud & (x.c > pc), loud & (x.c < pc)),
          "mktturn": (mkt == 1, mkt == 0)}
    up, dn = x.c > lagged(roll(x.h, piv, "max"), 1), x.c < lagged(roll(x.l, piv, "min"), 1)
    recent = tuple(pd.Series(s).rolling(10, min_periods=1).max().to_numpy() > 0 for s in (up, dn))
    return st, recent


def signals(x, rank, mkt, tf):
    st, pivot = states(x, rank, mkt, tf)
    for name, pair in st.items():
        for side in (0, 1):
            t = turned_on(pair[side])
            others = np.logical_and.reduce([p[side] for k, p in st.items() if k not in (name, "vol14")])
            for flt, ok in (("none", np.ones(x.n, bool)), ("pivot", pivot[side]), ("rest", others)):
                yield name, flt, t & ok, (1, -1)[side]


def main(tf, out):
    import main as m
    nifty = ROS.bars("^NSEI", "idx1d")["Close"].dropna()
    mkt = (nifty > nifty.rolling(200).mean()).astype(float)
    mkt[nifty.rolling(200).mean().isna()] = np.nan
    part, base, xs = {}, 0, []
    for s in sorted(set(m._load_nse_universe_from_file())):
        g = ROS.bars(s, "1d")
        if g is None or len(g) < 300:
            continue
        g = g.dropna()
        g = weekly(g) if tf == "1w" else g
        x = SimpleNamespace(**{k: g[c].to_numpy(float) for k, c in zip("ohlcv", ("Open", "High", "Low", "Close", "Volume"))}, n=len(g), base=base, sym=s, date=g.index)
        x.atr = U.atr14(x.h, x.l, x.c)
        bad = np.r_[False, np.abs(x.c[1:] / x.c[:-1] - 1) > (0.35 if tf == "1d" else 0.6)] | (x.o <= 0)
        zz = np.zeros(x.n, bool)
        tv = roll(x.c * x.v, 20, "mean") / (1e7 if tf == "1d" else 5e7)
        for k, v in {**{k: getattr(x, k) for k in "ohlc"}, "atr": x.atr, "bad": bad, "tv": np.nan_to_num(tv), "year": g.index.year, "late": g.index >= SPLIT,
                     "end": np.full(x.n, base + x.n - 1), "start": np.full(x.n, base), "sym": np.full(x.n, len(xs)), "eod": zz, "xl": zz, "xs": zz}.items():
            part.setdefault(k, []).append(np.asarray(v))
        base += x.n
        xs.append(x)
    b = {k: np.concatenate(v) for k, v in part.items()}
    b.update({"n" + k: -b[k] for k in "ohlc"})
    yr = LEN[tf][0]
    rank = pd.DataFrame({x.sym: pd.Series(x.c / lagged(x.c, yr), x.date) for x in xs}).sort_index().rank(axis=1, pct=True)
    sigs = {}
    for j, x in enumerate(xs):
        for name, flt, s, way in signals(x, rank[x.sym].reindex(x.date).to_numpy(), mkt.reindex(x.date, method="ffill").to_numpy(), tf):
            add(sigs, (name, flt, "eb1583"), x, s, way)
        for way in (1, -1):
            add(sigs, ("control", "none", "eb1583"), x, np.arange(x.n) % 10 == j % 10, way)
    rows = R.summary(I.score_all(b, sigs, tf, LEN[tf][4], cost=0.8, say=lambda *a, **k: None), tf)
    v = verdicts(rows)
    json.dump({"meta": {"universe": "full", "stocks_with_data": len(xs), "cost": 0.8, "start": "2016-01", "end": "2026-12-21", "oos_from": SPLIT}, "raw": rows,
               "what": "O'Neil filters as the trigger", "tf": tf, "symbols": len(xs), "from": "2016-01", "oos_from": SPLIT, "cost": 0.8, "hold": LEN[tf][4], "verdicts": v,
               "rows": [[r["tag"], r["metrics"]["n"], r["metrics"]["pfnet"], r["metrics"]["pfgross"], r["metrics"]["win_pct"], r["metrics"]["avg_net_pct"], r["metrics"]["avg_held_bars"],
                         r["metrics"]["ret_per_day_pct"], r["metrics"]["is"]["pfnet"], r["metrics"]["oos"]["pfnet"], r["metrics"]["t_high"]["pfnet"], r["metrics"]["t_high"]["n"]] for r in rows]}, open(out, "w"))
    for k, d in sorted(v.items(), key=lambda q: -q[1]["median_pfnet"]):
        print(k, {a: d[a] for a in ("median_pfnet", "early", "late", "median_trades", "median_ret_per_day", "cells_above_1", "pass")}, d["best"], flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:3])
