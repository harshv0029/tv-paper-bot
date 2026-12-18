"""B-2043 S2 (user 2026-12-18 "Build step 2 and 3 for nifty sensex now"): one registry row per wired NIFTY / SENSEX
category-sweep cell (docs/index_intraday_cells.json, from scripts/gen_index_intraday_cells.py over the B-2043 S1 index
category sweep). Metrics are the POOLED numbers (nifty + sensex) of the cell's signal + exit, stated as such in
`universe`; win % is not in the pooled line, so it is None (never guessed); hold = the pooled key's n-weighted average
hold from the same sweep (missing = None, which fails the View 1 max-hold check closed). Real entry is decided at read
time by the same viability gate as every other category (main._is_strategy_viable_for_real_money -> View 1 stack /
PFnet floor); these rows only make it judgeable. An empty cells file = no rows = no trades."""
import json
import os

import strategy_registry as sr

_CELLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "index_intraday_cells.json")
UNIVERSE = "nse_index_nifty50_sensex"
_CAT = {"buy": sr.TradeCategory.BUY, "short": sr.TradeCategory.SHORT_SELL}


def build(path: str = _CELLS):
    out = []
    try:
        with open(path) as f:
            doc = json.load(f)
        cells = doc.get("cells") or []
    except Exception:
        return out
    src = doc.get("source") or "index_category_sweep"
    seen = {x.name for x in sr.REGISTRY}
    for c in cells:
        try:
            name = c["tag"]
            if name in seen or c.get("sym") not in ("nifty", "sensex"):
                continue
            pf = float(c["pooled_pfnet"])
            if not pf > 1.0:
                continue
            seen.add(name)
            cat = _CAT.get(c.get("category"))
            cats = (cat, sr.TradeCategory.OPTIONS) if cat else (sr.TradeCategory.OPTIONS,)
            hh = c.get("pooled_avg_held_hrs")
            ref = f"index-category-sweep.yml {src} (pooled {c.get('pooled_tag') or ''}, cost 0.8%)"
            out.append(sr.StrategyDef(
                name=name, asset_class=sr.AssetClass.OPTIONS, categories=cats, timeframe=str(c["tf"]),
                status=sr.StrategyStatus.RESEARCH, entry_fn=None,
                metrics=sr.Metrics(pfnet=pf, pfgross=None, win_rate_pct=None, n_trades=int(c.get("pooled_n") or 0),
                                   avg_held_hrs=float(hh) if hh is not None else None,
                                   universe=UNIVERSE, run_ref=ref,
                                   sum_net_win_pct=c.get("sum_win_pct"), sum_net_loss_pct=c.get("sum_loss_pct")),
                source="scripts/index_category_sweep.py (main.py signal functions on ^NSEI / ^BSESN bars)",
                evidence=f"{ref}: pooled PFnet {pf} n={c.get('pooled_n')} (nifty + sensex); exit {c['exit']} "
                         f"ATR k {c['atr_k']}",
                notes="Live: B-2043 index engine (index_intraday.py); real leg = the most active CE (long) / PE (short) "
                      "within ATM +-10, max lots inside the existing caps, trailing SL; sold the same day "
                      "(last entry close-20, sell close-10)."))
        except Exception:
            continue
    return out
