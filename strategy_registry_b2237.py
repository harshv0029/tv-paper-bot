"""Research rows, entry_fn=None, never wired from here: flag breakout (B-617) at 4h / 1h / 15m / 5m on the 250 traded stocks, every stored
bar, 28-Dec-2026 (B-2237). None is above 1. The daily rows were registered earlier (strategy_registry_b2186.py) and keep their numbers."""
import json
import os

import strategy_registry as sr

FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data", "b617_flag_traded_list_20261228.json")
SOURCE = "flag breakout on the traded list, 28-Dec-2026 (B-2237)"


def build():
    out, seen = [], {s.name for s in sr.REGISTRY}
    try:
        runs = json.load(open(FILE))["runs"]
    except Exception as e:  # noqa: BLE001 - a missing file must not stop the registry
        print(f"[REGISTRY] b2237: {type(e).__name__}: {e}")
        return out
    for tf, run in runs.items():
        stocks = f"{run['symbols_fetched']} of {run['universe_size']}"
        ref = f"scripts/elder_patterns_research.py on market-data-v1, every stored {tf} bar, {stocks} stocks, cost {run['cost_round_trip']:.1%}"
        for r in run["rows"]:
            tag = r["tag"]
            if tag in seen or r["pfnet"] is None:
                continue
            seen.add(tag)
            out.append(sr.StrategyDef(
                name=tag, asset_class=sr.AssetClass.EQUITY_SWING, timeframe=tf, status=sr.StrategyStatus.RESEARCH, entry_fn=None,
                categories=(sr.TradeCategory.SHORT_SELL if "__short__" in tag else sr.TradeCategory.SWING,),
                metrics=sr.Metrics(pfnet=float(r["pfnet"]), pfgross=r["pf_gross"], win_rate_pct=float(r["win_pct"]), n_trades=int(r["n"]),
                                   avg_held_bars=float(r["avg_hold_bars"]), avg_held_raw_unit=f"{tf} bars",
                                   universe=f"traded list ({stocks} stocks with data)", run_ref=ref),
                source=SOURCE, notes="B-617: research only, not wired.",
                evidence=f"{ref}: PFnet {r['pfnet']}, gross {r['pf_gross']}, win {r['win_pct']}%, n={r['n']}, "
                         f"average hold {r['avg_hold_bars']} bars"))
    return out
