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
# Label of the index-backtest rows (B-2043 S1 run, all 1,042 results); tests list it with the other research sources.
SWEEP_SOURCE = "scripts/index_category_sweep.py run 50216120166 (index backtest rows)"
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
            if c.get("registry_name"):
                continue  # same-as-stocks cell: judged by the stock strategy's own registry row (no second row)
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


# ---------------------------------------------------------------------------------------------------------------
# B-2043 S1 results (user 2026-12-18 "Register them"): every tag in the saved index category sweep file, pass or fail,
# is its OWN research-only row with its real numbers (entry_fn=None: a row never trades; live index entries come only
# from docs/index_intraday_cells.json). Two kinds of tag: the 600 per-symbol cells (nifty or sensex alone) and the 442
# pooled `_pool` keys (nifty + sensex). PFnet undefined (no losing trade) is stored as 0.0 (fails closed, NOT a real
# zero; evidence says so; same precedent as strategy_registry_b1232). Raw data stays in the JSON.
_SWEEP_RUN = "50216120166"
_SWEEP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data",
                      f"index_category_sweep_{_SWEEP_RUN}.json")


def _f(x):
    try:
        return float(x) if x is not None else None
    except (TypeError, ValueError):
        return None


def build_sweep(path: str = _SWEEP):
    out = []
    try:
        with open(path) as f:
            doc = json.load(f)
    except Exception:
        return out
    seen = {x.name for x in sr.REGISTRY}
    try:
        with open(_CELLS) as f:
            wired = {c.get("tag") for c in (json.load(f).get("cells") or []) if not c.get("registry_name")}
    except Exception:
        wired = set()
    ref = f"index-category-sweep.yml run {_SWEEP_RUN} (cost 0.8%)"
    rows = [(k, v, False) for k, v in (doc.get("cells") or {}).items()]
    rows += [(k, v, True) for k, v in (doc.get("pooled_gt1") or {}).items()]
    for name, c, pooled in rows:
        try:
            if name in seen or "__v" not in name:
                continue
            seen.add(name)
            pf = _f(c.get("pfnet"))
            cat = _CAT.get(c.get("category")) or (sr.TradeCategory.SHORT_SELL if "__short__" in name
                                                  else sr.TradeCategory.BUY)
            uni = (UNIVERSE + "_pooled") if pooled else f"nse_index_{c.get('sym')}"
            sw, sl = _f(c.get("sum_win")), _f(c.get("sum_loss"))
            out.append(sr.StrategyDef(
                name=name, asset_class=sr.AssetClass.EQUITY_INTRADAY, categories=(cat,), timeframe=str(c.get("tf")),
                status=sr.StrategyStatus.RESEARCH, entry_fn=None,
                metrics=sr.Metrics(pfnet=pf if pf is not None else 0.0, pfgross=_f(c.get("pfgross")),
                                   win_rate_pct=_f(c.get("win_pct")), n_trades=int(c.get("n") or 0),
                                   avg_held_hrs=_f(c.get("avg_held_hrs")), universe=uni, run_ref=ref,
                                   sum_net_win_pct=sw, sum_net_loss_pct=sl),
                source=SWEEP_SOURCE,
                evidence=f"{ref}: {'pooled nifty + sensex' if pooled else c.get('sym')} n={c.get('n')} PFnet "
                         f"{pf if pf is not None else 'undefined (no losing trade; stored 0.0, fails closed)'}",
                notes=("Wired (user 2026-12-18 \"Wire them if they cross the pfnet\"): a B-2043 index engine cell; its "
                       "real entry is judged by the View 1 gate on THIS row's per-index numbers; same-day exit."
                       if name in wired else
                       "Backtest evidence (B-2043 S1 index sweep). Not a wired cell; never trades from this row.")))
        except Exception:
            continue
    return out
