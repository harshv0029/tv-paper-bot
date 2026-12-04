"""B-1863: replay the 14:45-15:30 IST window to decide whether the intraday cutoffs can move later for the 15:30 close.

From 07-Dec-2026 resting orders are purged at 15:30 (not 15:15), so a position the bot now closes at 15:10 could be
held to ~15:20/15:25. Holding longer adds no cost (same single round trip), so the question is only the sign of the
extra in-direction move. Cash trading always ran to 15:30, so the past 60 days of Yahoo 5m bars are valid evidence.

Universe = main._load_nse_universe_from_file() (full NSE, not NSE_FULL_UNIVERSE); bars via main.fetch_ohlc (the bot's
own data path); cost model main.ROUND_TRIP_COST_PCT is reported but not charged (an extension adds no trade).
Price at time t = Open of the 5m bar that starts at t (what an order at t sees).

Proxies for a position open at the cutoff (pre-registered, no tuning):
  long_held  = stock above its day open at the cutoff (an intraday long still trading),
  short_held = stock below its day open at the cutoff; in-direction return = -r.
Horizons: 15:10->15:20, 15:10->15:25 (equity flatten / swing deadline / F&O sweep), and for View 6 entries
14:45->15:00 / 15:00->15:20 on the index underlyings (^NSEI, ^NSEBANK, ^BSESN), direction = index vs its day open.
Decision rule (pre-registered): move a cutoff later only when the in-direction mean is > 0 AND more than half the
days have a positive day-mean; otherwise keep the cutoff.

Run: python scripts/b1863_close_window_replay.py  ->  docs/backtest_data/b1863_close_window_replay.json
"""
import concurrent.futures as cf
import datetime as dt
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

OUT = "docs/backtest_data/b1863_close_window_replay.json"
INDICES = ("^NSEI", "^NSEBANK", "^BSESN")
STOCK_LEGS = {"ext_1510_1520": ("15:10", "15:20"), "ext_1510_1525": ("15:10", "15:25")}
INDEX_LEGS = {"entry_1445_1500": ("14:45", "15:00"), "ext_1500_1520": ("15:00", "15:20"),
              "ext_1510_1525": ("15:10", "15:25")}


def _ist_frame(df):
    import pandas as pd
    ts = pd.to_datetime(df["Date"])
    ts = ts.dt.tz_convert("Asia/Kolkata") if ts.dt.tz is not None else ts.dt.tz_localize("UTC").dt.tz_convert("Asia/Kolkata")
    df = df.assign(_d=ts.dt.date, _t=ts.dt.strftime("%H:%M"))
    return df


def day_moves(df, legs: dict) -> list:
    """[(date, cond, leg, r_pct)] per day; cond = long_held / short_held from the price at the leg start vs day open."""
    out = []
    for d, g in _ist_frame(df).groupby("_d"):
        opens = dict(zip(g["_t"], g["Open"].astype(float)))
        day_open = float(g["Open"].iloc[0])
        if not day_open or g["_t"].iloc[0] > "09:20":
            continue
        for leg, (a, b) in legs.items():
            pa, pb = opens.get(a), opens.get(b)
            if not pa or not pb or pa <= 0:
                continue
            r = (pb / pa - 1.0) * 100.0
            if pa > day_open:
                out.append((str(d), "long_held", leg, r))
            elif pa < day_open:
                out.append((str(d), "short_held", leg, -r))
    return out


def summarise(rows: list) -> dict:
    """{leg: {cond: stats}} with trade-level and day-level views."""
    acc = {}
    for d, cond, leg, r in rows:
        a = acc.setdefault(leg, {}).setdefault(cond, {"n": 0, "s": 0.0, "ss": 0.0, "win": 0, "le_m1": 0, "days": {}})
        a["n"] += 1
        a["s"] += r
        a["ss"] += r * r
        a["win"] += r > 0
        a["le_m1"] += r <= -1.0
        dd = a["days"].setdefault(d, [0.0, 0])
        dd[0] += r
        dd[1] += 1
    out = {}
    for leg, conds in acc.items():
        for cond, a in conds.items():
            n = a["n"]
            mean = a["s"] / n
            var = max(a["ss"] / n - mean * mean, 0.0)
            dm = [v[0] / v[1] for v in a["days"].values()]
            dm_mean = sum(dm) / len(dm)
            dm_sd = math.sqrt(sum((x - dm_mean) ** 2 for x in dm) / max(len(dm) - 1, 1))
            out.setdefault(leg, {})[cond] = {
                "n": n, "mean_pct": round(mean, 4), "sd_pct": round(math.sqrt(var), 4),
                "win_pct": round(a["win"] / n * 100, 1), "loss_ge_1pct_share": round(a["le_m1"] / n * 100, 2),
                "days": len(dm), "day_mean_pct": round(dm_mean, 4),
                "day_t": round(dm_mean / (dm_sd / math.sqrt(len(dm))), 2) if dm_sd > 0 and len(dm) > 1 else None,
                "days_positive_pct": round(sum(x > 0 for x in dm) / len(dm) * 100, 1),
                "verdict": "move_later" if mean > 0 and sum(x > 0 for x in dm) > len(dm) / 2 else "keep"}
    return out


def _fetch(m, sym):
    try:
        df = m.fetch_ohlc(sym, "60d", "5m")
        return sym, df if df is not None and len(df) > 100 else None
    except Exception:  # noqa: BLE001
        return sym, None


def main():
    import main as m
    limit = int(os.environ.get("SYMBOL_LIMIT") or 0)
    syms = sorted(set(m._load_nse_universe_from_file()))
    if limit:
        syms = syms[:limit]
    stock_rows, idx_rows, got = [], {}, 0
    with cf.ThreadPoolExecutor(max_workers=8) as ex:
        for sym, df in ex.map(lambda s: _fetch(m, s), syms):
            if df is None:
                continue
            got += 1
            try:
                stock_rows.extend(day_moves(df, STOCK_LEGS))
            except Exception as e:  # noqa: BLE001
                print("ERROR", sym, str(e)[:120])
    for ix in INDICES:
        _, df = _fetch(m, ix)
        if df is not None:
            idx_rows[ix] = summarise(day_moves(df, INDEX_LEGS))
    res = {"backlog": "B-1863", "generated_utc": dt.datetime.utcnow().strftime("%Y-%m-%d %H:%M"),
           "universe": "main._load_nse_universe_from_file()", "n_symbols_requested": len(syms),
           "n_symbols_with_data": got, "interval": "5m", "period": "60d",
           "cost_round_trip_pct": m.ROUND_TRIP_COST_PCT, "cost_note": "not charged: an extension adds no trade",
           "decision_rule": "move_later iff in-direction mean > 0 and > 50% of days positive",
           "stocks": summarise(stock_rows), "indices": idx_rows}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(res, open(OUT, "w"), indent=1)
    print(json.dumps({k: res[k] for k in ("n_symbols_with_data", "stocks", "indices")}, indent=1)[:4000])


if __name__ == "__main__":
    main()
