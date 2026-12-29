"""B-2256: the top-3 rule (top3_break.py), one cell per side, metrics from scripts/top3_break_replay.py: the live rule functions over the
stored 5-minute candles of the 250 real-money stocks, 21-Jul to 22-Dec-2026."""
import json
import os

import strategy_registry as sr
import top3_break as T

_FN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data", "top3_break_replay_run_20261229.json")
SOURCE = "scripts/top3_break_replay.py"


def build():
    res = json.load(open(_FN))
    out = []
    for side, tag in T.TAGS.items():
        r, late = res["results"][tag], res["results"][tag + "|one_candle_late"]
        out.append(sr.StrategyDef(
            name=tag, asset_class=sr.AssetClass.EQUITY_INTRADAY,
            categories=(sr.TradeCategory.BUY if side == "long" else sr.TradeCategory.SHORT_SELL,), timeframe="5m",
            status=sr.StrategyStatus.RESEARCH, entry_fn=None,
            metrics=sr.Metrics(pfnet=r["pfnet"], pfgross=r["pfgross"], win_rate_pct=r["win_pct"], n_trades=r["n"], avg_held_hrs=r["avg_held_hrs"],
                               universe=f"{res['symbols']} real-money stocks", run_ref=f"{os.path.basename(_FN)}, {res['first_day']} to {res['last_day']}"),
            source=SOURCE,
            evidence=(f"PFnet {r['pfnet']} at 0.8%, {r['pfnet_at_0d17']} at the measured same-day cost of 0.17%, {r['pfnet_at_0d10']} at 0.10%; entered "
                      f"one candle late {late['pfnet_at_0d17']} at 0.17%. n={r['n']}, five months only; a like rule on 1-hour candles from 2024 "
                      "stayed below 1 (docs/STRATEGY_LEARNINGS.md 2026-12-29)."),
            notes="Top 3 of the 09:45 list, break of the day's biggest-volume candle, 1% stop, longs out 15:10, shorts 14:50 IST."))
    return out
