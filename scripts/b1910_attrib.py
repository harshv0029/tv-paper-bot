"""B-1910: per-symbol attribution of chosen book grid cells (is a pooled PFnet one real edge or a few bad-data symbols?).

Same frames, signal, entry, stop and exit code as scripts/book789_main_replay_job.py (main.py functions), full NSE
universe. Env: BOOKSET (789/1012), TF (e.g. 4h), TAGS (comma list of exact registry tags), OUT_DIR.
Writes b1910_attrib_<TF>.json: per tag pooled stats, top symbols by summed net, PFnet without the top 1/3/5 symbols,
every trade with |net| > 25% (date, symbol, gross) and per-symbol max single-bar move. Research only, never an order.
"""
import json
import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import book789_main_replay_job as J  # noqa: E402
B = J.B  # the bookset module the job chose (book789 or book1012)


def _pf(nets):
    w = sum(x for x in nets if x > 0)
    lo = -sum(x for x in nets if x < 0)
    return round(float(w / lo), 4) if lo > 0 else None


def wanted_cells(interval, tags):
    full = [(k, ex) for k in B.ATR_KS_EXT for ex in B.EXITS_EXT]
    out = {}
    for fam, var, pname, pv in J.cells():
        for k, ex in full:
            for side in (1, -1):
                t = B.tag(fam, var, "long" if side == 1 else "short", interval, pname, pv, k, ex)
                if t in tags:
                    out[t] = (fam, var, pv, k, ex, side)
    return out


def run(m, interval, tags, frames_iter, bench):
    cells = wanted_cells(interval, tags)
    cost = m.ROUND_TRIP_COST_PCT / 100.0
    per = {t: {} for t in cells}  # tag -> symbol -> list of net
    big = {t: [] for t in cells}
    maxbar = {}
    hold = B.HOLD[interval]
    seen = kept = 0
    for s, df in frames_iter:
        seen += 1
        if not J.keep_frame(df):
            continue
        kept += 1
        c = df["Close"].to_numpy(float)
        maxbar[s] = round(float(np.nanmax(np.abs(c[1:] / c[:-1] - 1))) * 100, 2) if len(c) > 1 else 0.0
        bars = {x: df[x].to_numpy(float) for x in ("Open", "High", "Low", "Close")}
        idx = pd.DatetimeIndex(df.index)
        pre_cache = {}
        for t, (fam, var, pv, k, ex, side) in cells.items():
            key = (fam, var, pv)
            if key not in pre_cache:
                pre_cache[key] = getattr(m, J.PRE_FN)(df, interval, fam, var, pv,
                                                      bench=bench if fam in J.BENCH_FAMS else None)
            for e, xi, g, reason in J.walk(m, bars, pre_cache[key], k, side, hold, ex):
                net = g - cost
                per[t].setdefault(s, []).append(net)
                if abs(net) > 0.25:
                    big[t].append({"symbol": s, "entry": str(idx[e]), "exit": str(idx[xi]), "net_pct": round(net * 100, 2),
                                   "reason": reason})
    res = {}
    for t, bys in per.items():
        allnets = [x for v in bys.values() for x in v]
        rank = sorted(bys.items(), key=lambda kv: -sum(kv[1]))
        res[t] = {"n": len(allnets), "pfnet": _pf(allnets),
                  "avg_net_pct": round(100 * sum(allnets) / len(allnets), 4) if allnets else None,
                  "top_symbols": [{"symbol": s, "n": len(v), "sum_net_pct": round(100 * sum(v), 2),
                                   "max_bar_move_pct": maxbar.get(s)} for s, v in rank[:15]],
                  "pfnet_without_top": {str(q): _pf([x for s, v in rank[q:] for x in v]) for q in (1, 3, 5, 10)},
                  "trades_abs_net_gt_25pct": sorted(big[t], key=lambda r: -abs(r["net_pct"]))[:40]}
    return {"tf": interval, "bookset": J.BOOKSET, "symbols_seen": seen, "symbols_kept": kept,
            "cost_round_trip_pct": m.ROUND_TRIP_COST_PCT, "functions": [f"main.{J.PRE_FN}", "main.book789_exit_reason"],
            "tags": res}


def main_():
    import main as m
    interval = os.environ.get("TF", "4h")
    tags = {x.strip() for x in os.environ.get("TAGS", "").split(",") if x.strip()}
    if not tags:
        raise SystemExit("TAGS empty")
    t0 = time.time()
    res = run(m, interval, tags, J.iter_frames(m, interval, 0, 1, None), J.fetch_bench(interval))
    res["elapsed_s"] = round(time.time() - t0, 1)
    out_dir = os.environ.get("OUT_DIR", os.path.join(ROOT, "docs", "backtest_data"))
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"b1910_attrib_{interval}.json")
    with open(path, "w") as f:
        json.dump(res, f, indent=1, default=str)
    for t, r in res["tags"].items():
        print(t, "n", r["n"], "pfnet", r["pfnet"], "without_top", r["pfnet_without_top"],
              "top", [(x["symbol"], x["sum_net_pct"]) for x in r["top_symbols"][:3]], flush=True)
    return path


if __name__ == "__main__":
    main_()
