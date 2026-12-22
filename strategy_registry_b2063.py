"""B-2063 (2026-12-21 IST): O'Neil daily-signal ENTRY-TRIGGER cells (run 7, Actions 50735607576, exit sweep,
RS ranked inside the live swing watchlist). One cell per setup (best return per held day among 1.00 < pooled PFnet < 99),
from docs/backtest_data/b2063_cells_run7.json. Part A (tf 1d): daily buy-stop at the signal day's high (pdhstop;
pdhstop_g2 skips a gap open > 2% above it). Part B (tf 1h): first 60m close above the first-hour high / PDH / both by the
window bar. Stop k x ATR14 at the signal bar, exits book789.exit_reason (EXIT_SPEC), max hold in daily bars, cost 0.8%.
Wiring = pooled PFnet > 1.00 (is_wired); real entry gated by View 1 viability at read time. PF 99 (no losing trade) is
undefined and stored 0.0 (fail closed, B-1232)."""
import json
import os

import strategy_registry as sr

_FN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data", "b2063_cells_run7.json")
RET_PER_DAY: dict = {}   # tag -> return per held day % (ordering)
CELLS: dict = {}         # tag -> raw row (part, family, entry, window, stop, exit, hold, ...)


def load_rows():
    try:
        return json.load(open(_FN)).get("cells", [])
    except Exception:
        return []


def build():
    out, seen = [], {x.name for x in sr.REGISTRY}
    for r in load_rows():
        try:
            tag = r["tag"]
            if tag in seen:
                continue
            pf = float(r["pfnet"])
            pf = 0.0 if pf >= 99 else pf
            hold_days = float(r["avg_hold_days"])
            RET_PER_DAY[tag] = float(r["ret_per_held_day_pct"])
            CELLS[tag] = r
            out.append(sr.StrategyDef(
                name=tag, asset_class=sr.AssetClass.EQUITY_SWING, categories=(sr.TradeCategory.SWING,),
                timeframe=r["tf"], status=sr.StrategyStatus.RESEARCH, entry_fn=None,
                metrics=sr.Metrics(pfnet=round(pf, 4), pfgross=None, win_rate_pct=float(r["win_pct"]),
                                   n_trades=int(r["n"]),
                                   # hold measured in daily bars; stored in bars of the tag's tf (B-1030 convention:
                                   # hours = bars x market hours per bar of the tf)
                                   avg_held_bars=round(hold_days * sr.market_hours_per_bar("1d")
                                                       / sr.market_hours_per_bar(r["tf"]), 2),
                                   avg_held_hrs=round(hold_days * sr.market_hours_per_bar("1d"), 3),
                                   universe="main.SWING_WATCHLIST (live RS population, rs_universe=n200)",
                                   run_ref="B-2063 run 7 (Actions 50735607576)"),
                source="b2063_exit_sweep.py",
                evidence=(f"B-2063 run 7: PFnet {pf:.4f}, win {r['win_pct']}%, n={r['n']}, avg_net {r['avg_net_pct']}%, "
                          f"avg_hold {hold_days:.2f} daily bars, ret/held day {r['ret_per_held_day_pct']}%; cost 0.8% "
                          f"round trip, ATR stop always set"),
                notes=(f"part {r['part']} trigger {r['entry']} {r['window']}, stop {r['stop']}, exit {r['exit']}, max hold "
                       f"{r['hold']} daily bars. Wiring = pooled PFnet > 1.00; real entry gated by View 1 viability.")))
            seen.add(tag)
        except Exception:
            continue
    return out
