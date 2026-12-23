#!/usr/bin/env python3
"""B-547 / B-558: what the skipped signals did next, against the ones that were taken. Offline, report only.

Reads docs/tables/signal_shadow_log.json and the stored 5-minute bars (run_on_store.py build 5m). One row per (day, strategy, stock,
direction); a stock that several strategies flag on one day is one bet, so the summary also gives the numbers per (day, stock,
direction). Entry = open of the first 5-minute bar after the log time. Per signal: net return after 1 / 3 / 5 / 10 trading days
(close, 0.8% cost) and the best and worst excursion inside 10 days (MFE / MAE). No stop: this measures the signal, not the exit.
The history is only as long as the log, so a row needs its full window to count.
Usage: STORE_BARS=DIR python3 scripts/shadow_forward_returns.py [--log F] [--csv OUT] [--json OUT]"""
import argparse
import collections
import csv
import json
import os
import sys

import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import run_on_store as ros  # noqa: E402
from shadow_log_report import pfnet  # noqa: E402

COST = 0.008
DAYS = (1, 3, 5, 10)


def unique(rows):
    """First log row per (day, tag, symbol, direction); taken wins over skipped."""
    out = {}
    for r in sorted(rows, key=lambda x: x["ts"]):
        k = (r["day"], r["strategy_tag"], r["symbol"], r["direction"])
        if k not in out or (r["taken"] and not out[k]["taken"]):
            out[k] = r
    return list(out.values())


def forward(df, ts, direction):
    """df = 5m bars (IST wall-clock index). None when no bar follows the signal."""
    import pandas as pd
    t = pd.Timestamp(ts, unit="s", tz="UTC").tz_convert("Asia/Kolkata").tz_localize(None)
    i = int(df.index.searchsorted(t, side="right"))
    if i >= len(df) or (df.index[i] - t).days > 5:
        return None
    d = 1 if direction == "long" else -1
    px = float(df["Open"].iloc[i])
    after = df.iloc[i:]
    day = after.index.normalize()
    udays = day.unique()
    out = {"entry": round(px, 2)}
    for k in DAYS:
        out[f"net{k}"] = round(d * (float(after["Close"][day <= udays[k]].iloc[-1]) / px - 1) - COST, 5) if len(udays) > k else None
    w = after[day <= udays[min(10, len(udays) - 1)]]
    hi, lo = float(w["High"].max()) / px - 1, float(w["Low"].min()) / px - 1
    out["mfe"], out["mae"] = (round(hi, 5), round(lo, 5)) if d > 0 else (round(-lo, 5), round(-hi, 5))
    return out


def group(rows, key):
    g = collections.defaultdict(list)
    for r in rows:
        g[key(r)].append(r)
    res = {}
    for k, v in g.items():
        e = {"signals": len(v), "mfe_avg_pct": round(100 * float(np.mean([x["mfe"] for x in v])), 2),
             "mae_avg_pct": round(100 * float(np.mean([x["mae"] for x in v])), 2)}
        for d in DAYS:
            r = [x[f"net{d}"] for x in v if x[f"net{d}"] is not None]
            e[f"d{d}"] = {"n": len(r), "pfnet": round(pfnet(r), 3) if r else None, "avg_pct": round(100 * float(np.mean(r)), 2) if r else None}
        res[" / ".join(map(str, k))] = e
    return res


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", default=os.path.join(ROOT, "docs", "tables", "signal_shadow_log.json"))
    ap.add_argument("--csv")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    d = json.load(open(a.log))
    rows = unique(d["rows"] if isinstance(d, dict) else d)
    cache, out, missing = {}, [], 0
    for r in rows:
        s = r["symbol"]
        if s not in cache:
            cache[s] = ros.bars(s, "5m")
        f = forward(cache[s], r["ts"], r["direction"]) if cache[s] is not None else None
        if f is None:
            missing += 1
            continue
        out.append({k: r[k] for k in ("day", "strategy_tag", "symbol", "direction", "taken", "reason")} | f)
    side = lambda r: "taken" if r["taken"] else "skipped"  # noqa: E731
    one = {}
    for r in out:
        k = (r["day"], r["symbol"], r["direction"])
        if k not in one or (r["taken"] and not one[k]["taken"]):
            one[k] = r
    res = {"log_days": [min(r["day"] for r in rows), max(r["day"] for r in rows)], "signals": len(rows), "no_bars": missing,
           "per_stock_day": group(one.values(), lambda r: (side(r), r["direction"])),
           "per_strategy_family": {k: v for k, v in group(out, lambda r: (side(r), r["direction"], r["strategy_tag"].split("__")[0])).items()
                                   if v["signals"] >= 20 or k.startswith("taken")}}
    print(json.dumps(res["per_stock_day"], indent=1))
    if a.json:
        json.dump(json.loads(json.dumps(res).replace("Infinity", "null")), open(a.json, "w"), indent=1)
    if a.csv:
        with open(a.csv, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(out[0]))
            w.writeheader()
            w.writerows(out)


if __name__ == "__main__":
    main()
