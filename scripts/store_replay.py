"""B-2168 / B-2107: replay rule sets on the stored market data (market_history.py) with main.py's own stop and exit code.

  --set unwired   unwired_rules.py families (B-2168)          --set 789 | 1012   books 7-12 families, through main.py
Stock list: --universe full = main._load_nse_universe_from_file(); live = main.NSE_FULL_UNIVERSE (what the bot scans).
Cost: --cost, default main.ROUND_TRIP_COST_PCT. Signal at a bar's close, entry at the next open, one position per stock and
direction, every stop width x exit of book789 (--grid base = the first 3 x 3), stop on every trade.
Dropped: a trade whose bars (from the signal bar to the exit) hold a bad print: a close, open, high or low over 40% from the
last close. NSE's daily limits do not allow it, so it is a data fault or an unadjusted corporate action.
`fit` = only trades whose stop is within --max-stop-pct (4.6% = what 1% risk can size today, B-2165). `ret_per_day_pct` as in
book789_main_replay_job. Volume filter: --min-turnover-cr = 20-bar average traded value, Rs crore a day, at the signal.
--tags FILE: only these tags (one per line). --shard k/n splits the stocks; --merge joins the shard files.
Usage: python3 scripts/store_replay.py --set unwired --tf 1w --out r.json"""
import argparse
import glob
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import book1012  # noqa: E402
import book789  # noqa: E402
import book789_main_replay_job as J  # noqa: E402
import market_history as mh  # noqa: E402
import unwired_rules as U  # noqa: E402

BAR_HOURS = {**J.BAR_HOURS, "1w": 31.25}
SOURCE = {"1w": "1d", "4h": "1h"}
BAD_MOVE = 0.40
BUCKETS = ("all", "is", "oos", "fit")


def bad_bars(df):
    """True where the bar cannot be real next to the last close."""
    pc = np.r_[np.nan, df["Close"].to_numpy(float)[:-1]]
    with np.errstate(invalid="ignore", divide="ignore"):
        x = np.array([np.abs(df[k].to_numpy(float) / pc - 1) > BAD_MOVE for k in ("Open", "High", "Low", "Close")])
    return x.any(axis=0) | (df[["Open", "Low"]].to_numpy(float) <= 0).any(axis=1)


def weekly(main, df):
    """(weekly bars, bad flag per week); a week not finished on the last stored day is dropped."""
    w = main.oneil_weekly_from_daily(df)
    per = df.index.to_period("W-FRI")
    bad = pd.Series(bad_bars(df), index=per).groupby(level=0).max().reindex(w.index).to_numpy(bool)
    w.index = w.index.to_timestamp(how="end").normalize()
    return w, bad


def frames(main, tf, syms, start, end, last_day):
    d = mh.load(SOURCE.get(tf, tf), syms, start, end)
    d = d.rename(columns={"o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"})
    for s, g in d.groupby("sym", sort=True):
        df = g.set_index("ts")[["Open", "High", "Low", "Close", "Volume"]].dropna().sort_index()
        if tf == "4h":
            df = J.to_4h(df)
        if tf == "1w":
            df, bad = weekly(main, df)
            keep = df.index <= last_day
            df, bad = df[keep], bad[keep]
        else:
            bad = bad_bars(df)
        if len(df) >= (120 if tf == "1w" else J.MIN_BARS):
            yield s, df, bad


def aligned(ref, index, tf):
    """Index / VIX closes on the stock's own bars, last known value carried forward; never a later one."""
    if ref is None or not len(ref):
        return None
    if tf == "1w":
        ref = ref.groupby(ref.index.to_period("W-FRI")).last()
        ref.index = ref.index.to_timestamp(how="end").normalize()
    return ref.reindex(index, method="ffill").to_numpy(float)


def specs(main, setname, tf, families, grid):
    """(key builder, precompute call, hold) for every rule cell."""
    if setname == "unwired":
        for fam, var, p, hold in U.cells(tf, families):
            yield (lambda d, k, ex, a=(fam, var, tf, p, hold): U.tag(a[0], a[1], d, a[2], a[3], a[4], k, ex),
                   lambda df, ref, a=(fam, p): U.precompute(df, tf, a[0], a[1], bench=ref["bench"], vix=ref["vix"],
                                                                      tri_desc=main.tri_desc_signal_on_last_bar), hold)
        return
    B, fn = (book1012, main.book1012_precompute) if setname == "1012" else (book789, main.book789_precompute)
    bench_fams = getattr(B, "BENCH_FAMILIES", ("ltcm_relval",))
    for fam, (variants, pname, pvals) in B.FAMILIES.items():
        for var in variants if not families or fam in families else ():
            for pv in pvals:
                yield (lambda d, k, ex, a=(fam, var, pname, pv): B.tag(a[0], a[1], d, tf, a[2], a[3], k, ex),
                       lambda df, ref, a=(fam, var, pv): fn(df, tf, *a, bench=ref["bench_s"] if a[0] in bench_fams else None),
                       B.HOLD[tf])


def add(acc, key, bucket, net, gross, held, stop_pct):
    a = acc.setdefault(key, {}).setdefault(bucket, [0] + [0.0] * 8)
    for i, x in enumerate((1, net > 0, max(net, 0), min(net, 0), max(gross, 0), min(gross, 0), held, stop_pct, max(a[8], net) - a[8])):
        a[i] += float(x) if i else x


def run(main, a):
    pairs = [(k, ex) for k in book789.ATR_KS_EXT for ex in book789.EXITS_EXT] if a.grid == "ext" else \
        [(k, ex) for k in book789.ATR_KS for ex in book789.EXITS]
    only = {x.strip() for x in open(a.tags) if x.strip()} if a.tags else None
    syms = sorted(set(main._load_nse_universe_from_file() if a.universe == "full" else main.NSE_FULL_UNIVERSE))
    k, n = (int(x) for x in a.shard.split("/"))
    syms = [s for s in syms if s.endswith(".NS")][:a.limit or None][k::n]
    src = SOURCE.get(a.tf, a.tf)
    ref = mh.load("idx1d" if src == "1d" else src, ["^NSEI", "^INDIAVIX"], a.start, a.end)
    ref = {s: g.set_index("ts")["c"].sort_index() for s, g in ref.groupby("sym")}
    vix = mh.load("idx1d", ["^INDIAVIX"], a.start, a.end).set_index("ts")["c"].sort_index()
    nifty = ref.get("^NSEI")
    if a.tf == "4h" and nifty is not None:
        nifty = J.to_4h(pd.DataFrame({k_: nifty for k_ in ("Open", "High", "Low", "Close", "Volume")}))["Close"]
    cost, acc, used, dropped = a.cost / 100.0, {}, 0, 0
    todo = list(specs(main, a.set, a.tf, a.families.split(",") if a.families else None, a.grid))
    dirs = [x for x in (("long", 1), ("short", -1)) if x[0] in a.dirs.split(",")]
    if only is not None:  # a rule none of whose cells is asked for is not computed at all
        todo = [t for t in todo if any(t[0](d, k_, ex) in only for d, _ in dirs for k_, ex in pairs)]
    print(f"{a.set} {a.tf}: {len(todo)} rules x {len(pairs)} stop/exit pairs, {len(syms)} stocks", flush=True)
    for s, df, bad in frames(main, a.tf, syms, a.start, a.end, pd.Timestamp(a.end)):
        used += 1
        bars = {c: df[c].to_numpy(float) for c in ("Open", "High", "Low", "Close")}
        year, cut = df.index.year.to_numpy(), pd.Timestamp(a.oos_from, tz=df.index.tz)
        badsum = np.r_[0, np.cumsum(bad)]
        day_value = (df["Close"] * df["Volume"]).rolling(20).mean().to_numpy() * (6.25 / BAR_HOURS[a.tf]) / 1e7
        r = {"bench": aligned(nifty, df.index, a.tf), "bench_s": nifty, "vix": aligned(vix, df.index, a.tf) if src == "1d" else None}
        for name, pre_fn, hold in todo:
            pre = pre_fn(df, r)
            if a.min_turnover_cr:
                pre = {**pre, "sig": np.where(day_value >= a.min_turnover_cr, pre["sig"], 0)}
            for d, side in dirs:
                if not (pre["sig"] == side).any():
                    continue
                for k_, ex in pairs:
                    key = name(d, k_, ex)
                    if only is not None and key not in only:
                        continue
                    for e, xi, g, _why in J.walk(main, bars, pre, k_, side, hold, ex):
                        if badsum[xi + 1] - badsum[e - 1]:
                            dropped += 1
                            continue
                        ep = bars["Open"][e]
                        sp = abs(ep - main.book789_stop(ep, float(pre["atr"][e - 1]), k_, d)) / ep * 100
                        row = (g - cost, g, xi - e + 1, sp)
                        for b in ("all", "oos" if df.index[e] >= cut else "is", f"y{year[e]}") + (("fit",) if sp <= a.max_stop_pct else ()):
                            add(acc, key, b, *row)
    meta = {k_: v for k_, v in vars(a).items() if k_ not in ("merge", "out")}
    return {"meta": {**meta, "stocks_with_data": used, "bad_print_trades_dropped": dropped}, "acc": acc}


def _pf(p, q):
    return round(p / -q, 4) if q < 0 else (None if p == 0 else 99.0)


def summary(acc, tf):
    rows = []
    for key, bk in acc.items():
        def m(b):
            x = bk.get(b)
            if not x:
                return {"n": 0, "pfnet": None}
            n = x[0]
            return {"n": n, "pfnet": _pf(x[2], x[3]), "pfgross": _pf(x[4], x[5]), "win_pct": round(100 * x[1] / n, 2),
                    "avg_net_pct": round(100 * (x[2] + x[3]) / n, 4), "avg_held_bars": round(x[6] / n, 2),
                    "avg_stop_pct": round(x[7] / n, 2)}
        mt = m("all")
        mt["pfnet_without_best_trade"] = _pf(bk["all"][2] - bk["all"][8], bk["all"][3])
        mt["avg_held_hours"] = round(mt["avg_held_bars"] * BAR_HOURS[tf], 2)
        mt["ret_per_day_pct"] = round(mt["avg_net_pct"] / max(mt["avg_held_hours"] / 6.25, 1.0), 4)
        mt.update({b: m(b) for b in BUCKETS[1:]}, by_year={b[1:]: [m(b)["n"], m(b)["pfnet"]] for b in sorted(bk) if b[0] == "y"})
        rows.append({"tag": key, "tf": tf, "metrics": mt})
    return sorted(rows, key=lambda r: -(r["metrics"]["ret_per_day_pct"]))


def merge(parts):
    acc = {}
    for p in parts:
        for key, bk in p["acc"].items():
            for b, x in bk.items():
                y = acc.setdefault(key, {}).setdefault(b, [0] + [0.0] * 8)
                acc[key][b] = [i + j for i, j in zip(y[:8], x[:8])] + [max(y[8], x[8])]
    meta = dict(parts[0]["meta"], shard=f"{len(parts)} merged",
                **{k: sum(p["meta"][k] for p in parts) for k in ("stocks_with_data", "bad_print_trades_dropped")})
    return {"meta": meta, "acc": acc}


def main_cli(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=("unwired", "789", "1012"), default="unwired")
    ap.add_argument("--tf", choices=tuple(BAR_HOURS), default="1d")
    ap.add_argument("--universe", choices=("full", "live"), default="full")
    ap.add_argument("--families", default="")
    ap.add_argument("--dirs", default="long,short")
    ap.add_argument("--grid", choices=("ext", "base"), default="ext")
    ap.add_argument("--tags", default="")
    ap.add_argument("--cost", type=float)
    ap.add_argument("--start", default="2016-01-01")
    ap.add_argument("--end", default="2026-12-21")
    ap.add_argument("--oos-from", default="2024-01-01")
    ap.add_argument("--max-stop-pct", type=float, default=4.6)
    ap.add_argument("--min-turnover-cr", type=float, default=0.0)
    ap.add_argument("--shard", default="0/1")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--merge", default="", help="glob of raw shard files to join instead of running")
    ap.add_argument("--raw", action="store_true", help="write the shard's sums, for --merge")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.merge:
        res = merge([json.load(open(f)) for f in sorted(glob.glob(a.merge))])
        a.tf = res["meta"]["tf"]
    else:
        import main as bot
        a.cost = bot.ROUND_TRIP_COST_PCT if a.cost is None else a.cost
        res = run(bot, a)
    out = res if a.raw else {"meta": res["meta"], "rows": summary(res["acc"], a.tf)}
    with open(a.out, "w") as f:
        json.dump(out, f)
    if not a.raw:
        ok = [r for r in out["rows"] if r["metrics"]["n"] >= 50 and (r["metrics"]["pfnet"] or 0) > 1]
        print(f"{len(out['rows'])} cells, {len(ok)} with 50+ trades and PFnet > 1.00; {out['meta']}")
        for r in ok[:15]:
            m = r["metrics"]
            print(r["tag"], "PFnet", m["pfnet"], "n", m["n"], "%/day", m["ret_per_day_pct"], "later years", m["oos"]["pfnet"],
                  "fit", m["fit"]["n"], m["fit"]["pfnet"])
    return out


if __name__ == "__main__":
    main_cli()
