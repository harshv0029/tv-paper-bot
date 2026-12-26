"""B-2194 (user 2026-12-23): option sellers (View 6) and credit spreads (View 7) on the buyers' own signals, scripts/b2194_sellers.py.
All 5,400 cells are in docs/backtest_data/b2194_sellers_20261224.csv.gz; rows here are every cell above 1.00 and, for a rule with none, its
best cell. Premiums come from a formula with the volatility of the day before, which flatters sellers: selling both sides every day with no
signal shows 1.3 to 1.6 on the same prices. entry_fn=None, no real order; they trade on paper on real quotes (scripts/fno_paper_book.py)."""
import csv
import gzip
import os

import strategy_registry as sr

FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data", "b2194_sellers_20261224.csv.gz")
SOURCE = "scripts/b2194_sellers.py (B-2194)"
RUN = "option sellers on proxy premiums, NIFTY and SENSEX, 21-Sep-2026 (1h: 23-Dec-2025) to 18-Dec-2026 (scripts/b2194_sellers.py)"


def chosen():
    rules = {}
    with gzip.open(FILE, "rt") as f:
        for r in csv.DictReader(f):
            p = r["tag"].split("__")
            if not p[1].startswith("control"):
                rules.setdefault((p[0], p[1], p[3]), []).append(r)
    out = []
    for some in rules.values():
        good = [r for r in some if float(r["pfnet"]) > 1]
        out += [dict(r, cells=len(some), above=len(good)) for r in good or [max(some, key=lambda r: float(r["pfnet"]))]]
    return out


def build():
    try:
        rows = chosen()
    except Exception as e:  # noqa: BLE001 - a missing file must not stop the registry
        print(f"[REGISTRY] b2194: {type(e).__name__}: {e}")
        return []
    out = []
    for r in rows:
        single, tf = r["tag"].startswith("sold_opt"), r["tag"].split("__")[3]
        out.append(sr.StrategyDef(
            name=r["tag"], asset_class=sr.AssetClass.OPTIONS, timeframe=tf, status=sr.StrategyStatus.RESEARCH, entry_fn=None, source=SOURCE,
            categories=(sr.TradeCategory.OPTIONS if single else sr.TradeCategory.OPTIONS_MULTI,),
            metrics=sr.Metrics(pfnet=float(r["pfnet"]), pfgross=None, win_rate_pct=float(r["win_pct"]), n_trades=int(r["n"]), avg_held_hrs=float(r["avg_hold_h"]),
                               avg_held_bars=None, avg_held_raw_unit="hours", universe="NIFTY+SENSEX, premium worked out from VIX (not real quotes)", run_ref=RUN),
            evidence=f"{RUN}: PFnet {r['pfnet']}, n={r['n']}, first half {r['pfnet_1st_half']}, second half {r['pfnet_2nd_half']}, worst {r['worst_pct']}% of capital",
            notes=f"FORMULA-PRICED (premium worked out from VIX, no real quote): flatters sellers, not evidence for real money. {r['above']} of {r['cells']} stop x target cells above 1.00. Return on " + ("an ESTIMATED margin of 15% of the index value." if single else "the most it can lose.")))
    return out
