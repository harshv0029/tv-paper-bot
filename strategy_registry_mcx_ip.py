"""B-2023 (user 2026-12-17 "It is not paper only for mcx ... make sure that it is wired for real money trading"): one
registry row per wired MCX category-sweep cell (docs/mcx_intraday_cells.json, MCX category sweep run 49830128436, pooled
PFnet > 1.00 over the COMEX proxies gc/si/cl/ng). The metrics are the POOLED numbers of the cell's signal + exit (the
per-symbol artifact is not readable from this environment), stated as such in `universe`; win % is not in the pooled line, so
it is None (never guessed); hold comes from the sweep results (B-2042). Real entry is decided at read time by the same viability gate as every
other category (main._is_strategy_viable_for_real_money -> explorer stack / PFnet floor); these rows only make it judgeable."""
import json
import os

import strategy_registry as sr

_CELLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "mcx_intraday_cells.json")
_RUN = "49830128436"
# B-2042 (user 2026-12-18 "Yes to both"): the View 1 slots all set a max hold and a missing hold fails it, so every MCX
# cell read not viable. The pooled average hold (n-weighted across gc/si/cl/ng, same pooled line as the PFnet) comes
# from the sweep's own results (.github/workflows/mcx-cell-holds.yml). No file / no row: hold stays None (fail closed).
_HOLDS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data", f"mcx_cell_holds_{_RUN}.json")


def _load_holds() -> dict:
    try:
        return json.load(open(_HOLDS)).get("holds") or {}
    except Exception:
        return {}
_CAT = {"buy": sr.TradeCategory.BUY, "short": sr.TradeCategory.SHORT_SELL, "swing": sr.TradeCategory.SWING,
        "swing_short": sr.TradeCategory.SHORT_SELL, "multiday": sr.TradeCategory.SWING}


def build():
    out = []
    try:
        cells = json.load(open(_CELLS)).get("cells") or []
    except Exception:
        return out
    seen = {x.name for x in sr.REGISTRY}
    holds = _load_holds()
    for c in cells:
        try:
            name = c["tag"]
            if name in seen:
                continue
            seen.add(name)
            cat = _CAT.get(c.get("category"))
            cats = (cat, sr.TradeCategory.COMMODITY) if cat else (sr.TradeCategory.COMMODITY,)
            pf = float(c["pooled_pfnet"])
            hh = (holds.get(name) or {}).get("pooled_avg_held_hrs")
            ref = f"mcx-category-sweep.yml run {_RUN} (pooled {c.get('pooled_tag') or ''}, cost 0.8%)"
            out.append(sr.StrategyDef(
                name=name, asset_class=sr.AssetClass.FUTURES, categories=cats, timeframe=str(c["tf"]),
                status=sr.StrategyStatus.RESEARCH, entry_fn=None,
                metrics=sr.Metrics(pfnet=pf, pfgross=None, win_rate_pct=None, n_trades=int(c.get("pooled_n") or 0),
                                   avg_held_hrs=float(hh) if hh is not None else None,  # B-2042
                                   universe="mcx_proxy_pool_gc_si_cl_ng", run_ref=ref,
                                   sum_net_win_pct=c.get("sum_win_pct"), sum_net_loss_pct=c.get("sum_loss_pct")),  # B-2036
                source="scripts/mcx_category_sweep.py (main.py signal functions on COMEX proxy bars)",
                evidence=f"{ref}: pooled PFnet {pf} n={c.get('pooled_n')} (all 4 symbols); exit {c['exit']} ATR k {c['atr_k']}",
                notes="Live: B-2023 MCX engine (mcx_intraday.py); real leg = 1 lot MCX option (CE long / PE short) with trailing "
                      "SL, held until the paper twin closes (intraday cells sold same day)."))
        except Exception:
            continue
    return out
