"""Scores book_ideas_daily.py (and any other rule that gives signals per bar) on the stored candles with the bot's own stops and exits:
every rule x both directions x 5 ATR stops x 11 exits, next-open entry, one trade per stock at a time, 0.8% cost.
usage: MARKET_DATA_CACHE=... python3 scripts/idea_replay.py --tf 1d --ideas gapforce,bases --out out.json"""
import argparse
import glob
import json
import os
import sys
import time
from types import SimpleNamespace

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import store_replay as R  # noqa: E402
import market_history as mh  # noqa: E402
import book789  # noqa: E402
import book_ideas_daily as D  # noqa: E402
import unwired_rules as U  # noqa: E402

HOLD = {"1w": 12, "1d": 30, "4h": 30, "1h": 40}


def table(main, a, on_stock=None):
    """All stocks joined (R.score's input), one namespace per stock and the tickers in order."""
    syms = R.universe_and_refs(main, a)[0]
    split = None
    if "splitrun" in a.ideas.split(","):
        d = mh.load("1d", syms, a.start, a.end)
        split = {s: g.set_index("ts").split for s, g in d[d.split > 0].groupby("sym")}
    part, base, names = {}, 0, []
    cut0, cut1 = pd.Timestamp(a.start) + pd.Timedelta(days=90), pd.Timestamp("2026-01-01")
    for s, df, bad in R.frames(main, a.tf, syms, a.start, a.end, pd.Timestamp(a.end)):
        n = len(df)
        x = SimpleNamespace(**{k: df[q].to_numpy(float) for k, q in zip("ohlcv", ("Open", "High", "Low", "Close", "Volume"))}, n=n, sym=s, base=base)
        x.atr = U.atr14(x.h, x.l, x.c)
        i = df.index if df.index.tz is None else df.index.tz_localize(None)
        x.day, x.index = i.normalize(), i
        x.listed, x.late = cut0 < i[0] < cut1, i[0] >= cut1
        if split is not None:
            x.split = split[s].reindex(df.index).fillna(0).to_numpy(float) if s in split else np.zeros(n)
        tv = (df["Close"] * df["Volume"]).rolling(20).mean().to_numpy() * (6.25 / R.BAR_HOURS[a.tf]) / 1e7
        cols = {**{k: getattr(x, k) for k in "ohlc"}, "atr": x.atr, "bad": bad, "tv": tv, "year": df.index.year, "late": i >= pd.Timestamp(a.oos_from),
                "end": np.full(n, base + n - 1), "start": np.full(n, base), "sym": np.full(n, len(names)), "eod": np.zeros(n, bool), "xl": np.zeros(n, bool), "xs": np.zeros(n, bool)}
        for k, v in cols.items():
            v = np.asarray(v)
            part.setdefault(k, []).append(v.astype(np.float32) if v.dtype == np.float64 and a.tf not in ("1d", "1w") else v)  # half the memory
        if on_stock:
            on_stock(x)
        base += n
        names.append(s)
    b = {k: np.concatenate(v) for k, v in part.items()}
    b.update({"n" + k: -b[k] for k in "ohlc"})
    return b, names


def mirrored(x):
    y = SimpleNamespace(**vars(x))
    y.o, y.h, y.l, y.c, y.atr = 1 / x.o, 1 / x.l, 1 / x.h, 1 / x.c, x.atr / x.c ** 2
    return y


def collect(sigs, x, fns):
    for f in fns:
        for flip, y in ((1, x), (-1, mirrored(x))):
            for key, (s, way) in f(y).items():
                i = np.flatnonzero(s)
                i = i[i < x.n - 2]
                if len(i):
                    sigs.setdefault(key, []).append((x.base + i, np.full(len(i), way * flip)))


def score_all(b, sigs, tf, hold, cost=0.8, fit=4.6, pairs=None, say=print):
    pairs = pairs or [(k, ex) for k in book789.ATR_KS_EXT for ex in book789.EXITS_EXT]
    acc, kf = {}, book789.kf
    for (fam, var, p), parts in sorted(sigs.items()):
        t0 = time.time()
        where, way = (np.concatenate([q[j] for q in parts]) for j in (0, 1))
        o = np.argsort(where, kind="stable")
        where, way = where[o], way[o]

        def name(d, k, ex):
            q = sorted([f"atr{kf(float(k))}", f"exit{ex}", f"hold{hold}"] + p.split("_"))
            return f"{fam}__{var}_mr__{d}__{tf}__" + "_".join(q) + "__v1"
        R.score(b, acc, name, hold, where, way, (("long", 1), ("short", -1)), pairs, cost, fit)
        say(f"{fam} {var} {p}: {len(where)} signals, {time.time() - t0:.0f} s", flush=True)
    return acc


def main_cli(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--tf", default="1d", choices=tuple(HOLD))
    ap.add_argument("--ideas", required=True)
    ap.add_argument("--universe", default="full")
    ap.add_argument("--families", default="")
    ap.add_argument("--start", default="2016-01-01")
    ap.add_argument("--end", default="2026-12-21")
    ap.add_argument("--oos-from", default="")
    ap.add_argument("--shard", default="0/1")
    ap.add_argument("--raw", action="store_true", help="write this shard's sums, for --merge")
    ap.add_argument("--merge", default="", help="glob of raw shard files to join instead of running")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.merge:
        res = R.merge([json.load(open(f)) for f in sorted(glob.glob(a.merge))])
        json.dump({"meta": res["meta"], "rows": R.summary(res["acc"], a.tf)}, open(a.out, "w"))
        return None
    a.oos_from = a.oos_from or ("2022-01-01" if a.tf in ("1d", "1w") else "2025-07-01")
    import main as bot
    sigs, fns = {}, [D.ONE_STOCK[x] for x in a.ideas.split(",")]
    b, names = table(bot, a, lambda x: collect(sigs, x, fns))
    acc = score_all(b, sigs, a.tf, HOLD[a.tf])
    meta = {"set": "ideas", "tf": a.tf, "ideas": a.ideas, "universe": a.universe, "cost": 0.8, "start": a.start, "end": a.end, "oos_from": a.oos_from,
            "max_stop_pct": 4.6, "stocks_with_data": len(names), "bad_print_trades_dropped": 0, "shard": a.shard}
    with open(a.out, "w") as f:
        json.dump({"meta": meta, "acc": acc} if a.raw else {"meta": meta, "rows": R.summary(acc, a.tf)}, f)
    return acc


if __name__ == "__main__":
    main_cli()
