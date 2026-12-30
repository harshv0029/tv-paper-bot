"""B-1899: replay View 6 paper legs through legacy (paper twin, tick trail) vs B-1897 (5m close trail + ATR floor +
catastrophe SL, limit-at-mid entry), sweeping the trail arm delay. Uses the real main._fno_v6_close_trail on the
exported fo_option_candles (docs/backtest_data/fo_option_candles/<day>.json.gz, fo-candles-export.yml).
Net = gross - 0.8% cost model. Legacy real estimate also subtracts the observed +1.5% market-entry slippage (B-1897).
Usage: python3 scripts/b1899_v6_replay.py [--arms 0,60,120,300,600] [--out docs/backtest_data/b1899_v6_replay.json]"""
import argparse
import datetime as dt
import glob
import gzip
import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import main  # noqa: E402

COST_PCT = 0.8
LEGACY_SLIP_PCT = 1.5
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
EOD = dt.time(15, 10)
RIGHT = {"CALL": "CE", "PUT": "PE"}  # the export says call / put, the paper legs CE / PE


def load_candles(paths):
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE fo_option_candles (instrument_token TEXT, underlying TEXT, right TEXT, strike REAL, "
              "expiry TEXT, bucket_start_ts REAL, open REAL, high REAL, low REAL, close REAL)")
    for p in paths:
        with gzip.open(p, "rt") as f:
            for r in json.load(f).get("rows") or []:
                c.execute("INSERT INTO fo_option_candles VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (str(r["instrument_token"]), str(r.get("underlying") or "").upper(),
                           RIGHT.get(str(r.get("right") or "").upper(), str(r.get("right") or "").upper()),
                           float(r.get("strike") or 0), str(r.get("expiry") or ""),
                           float(r["bucket_start_ts"]), r["open"], r["high"], r["low"], r["close"]))
    c.execute("CREATE INDEX i ON fo_option_candles (instrument_token, bucket_start_ts)")
    return c


def _token(c, t):
    """Candle token of a paper leg 'UND STRIKE CE DD-Mon-YYYY' on its day (expiry matched by date when listed)."""
    try:
        und, strike, right, exp = t["contract"].split()[:4]
        want = dt.datetime.strptime(exp, "%d-%b-%Y").date()
    except ValueError:
        return None
    rows = c.execute("SELECT DISTINCT instrument_token, expiry FROM fo_option_candles WHERE underlying = ? AND right = ? "
                     "AND ABS(strike - ?) < 0.01 AND bucket_start_ts BETWEEN ? AND ?",
                     (und.upper(), right.upper(), float(strike), float(t["opened_ts"]) - 3600,
                      float(t["opened_ts"]) + 3600)).fetchall()
    for r in rows:
        for fmt in ("%d-%b-%Y", "%Y-%m-%d", "%d%b%Y", "%d-%m-%Y"):
            try:
                if dt.datetime.strptime(r["expiry"][:11], fmt).date() == want:
                    return r["instrument_token"]
            except ValueError:
                continue
    return rows[0]["instrument_token"] if len(rows) == 1 else None


def sim_b1897(c, t, var, token, arm_s):
    main.FNO_V6_REAL_TRAIL_ARM_S = arm_s
    opened, entry = float(t["opened_ts"]), float(t["entry_price"])
    row = {"entry_price": entry, "opened_at": opened, "instrument_token": token}
    d = dt.datetime.fromtimestamp(opened, IST).date()
    eod = dt.datetime.combine(d, EOD, IST).timestamp()
    mirrored = (t.get("close_reason") or "").split(" ")[0] != "trailing_sl"  # hold/EOD paper exits still sell
    bars = c.execute("SELECT bucket_start_ts AS s, MIN(low) AS lo, close FROM fo_option_candles WHERE instrument_token = ? "
                     "AND bucket_start_ts + 300 > ? GROUP BY bucket_start_ts ORDER BY bucket_start_ts",
                     (token, opened)).fetchall()
    resting = main._fno_v6_close_trail(c, row, var, now_ts=opened)["resting"]
    last = None
    for b in bars:
        te = b["s"] + 300
        if mirrored and t.get("close_ts") and te > float(t["close_ts"]):
            return float(t["close_price"]), "paper_exit"
        if te > eod:
            return (last if last is not None else entry), "eod_1510"
        if b["lo"] <= resting:
            return resting, "catastrophe_sl"
        ct = main._fno_v6_close_trail(c, row, var, now_ts=te + 1)
        last = b["close"]
        if ct["breach"]:
            return b["close"], "close_trail"
        resting = max(resting, ct["resting"])
    return (last if last is not None else entry), "data_end"


def stats(nets):
    w = [x for x in nets if x > 0]
    l = [-x for x in nets if x <= 0]
    return {"n": len(nets), "win_pct": round(100 * len(w) / len(nets), 2) if nets else None,
            "pfnet": round(sum(w) / sum(l), 4) if l and sum(l) > 0 else None,
            "avg_net_pct": round(sum(nets) / len(nets), 4) if nets else None, "sum_net_pct": round(sum(nets), 2)}


def run(trades, c, arms):
    variants = {v.get("tag"): v for v in main.FNO_MOMO_VARIANTS}
    out = {"legacy_paper": [], "legacy_real_est": [], **{f"b1897_arm{a}": [] for a in arms}}
    reasons = {f"b1897_arm{a}": {} for a in arms}
    skipped = {"no_variant": 0, "no_candles": 0}
    for t in trades:
        var = variants.get(t["tag"])
        if not var:
            skipped["no_variant"] += 1
            continue
        tok = _token(c, t)
        if not tok:
            skipped["no_candles"] += 1
            continue
        out["legacy_paper"].append(float(t["net_pct"]))
        out["legacy_real_est"].append(float(t["net_pct"]) - LEGACY_SLIP_PCT)
        for a in arms:
            px, why = sim_b1897(c, t, var, tok, a)
            out[f"b1897_arm{a}"].append(100.0 * (px / float(t["entry_price"]) - 1.0) - COST_PCT)
            reasons[f"b1897_arm{a}"][why] = reasons[f"b1897_arm{a}"].get(why, 0) + 1
    return {"skipped": skipped, "cells": {k: stats(v) for k, v in out.items()}, "exit_reasons": reasons}


def main_cli():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arms", default="0,60,120,300,600")
    ap.add_argument("--out", default=os.path.join(ROOT, "docs", "backtest_data", "b1899_v6_replay.json"))
    a = ap.parse_args()
    paths = sorted(glob.glob(os.path.join(ROOT, "docs", "backtest_data", "fo_option_candles", "*.json.gz")))
    days = {os.path.basename(p)[:10] for p in paths}
    with open(os.path.join(ROOT, "docs", "tables", "fno_momo_paper_trades.json")) as f:
        trades = [t for t in json.load(f)["rows"] if t["status"] != "open" and t.get("day") in days]
    res = run(trades, load_candles(paths), [int(x) for x in a.arms.split(",")])
    res.update(days=sorted(days), trades=len(trades), cost_pct=COST_PCT, legacy_slip_pct=LEGACY_SLIP_PCT)
    with open(a.out, "w") as f:
        json.dump(res, f, indent=1)
    print(json.dumps(res["cells"], indent=1))


if __name__ == "__main__":
    main_cli()
