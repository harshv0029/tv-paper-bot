"""B-2281: the 15-minute Buy / Sell indicator (indicator15.py), metrics from scripts/indicator15_replay.py: the live functions over the stored 15-minute
candles, all days together. Every row holds the PFnet MEASURED at the cost of what is traded (shares 0.10%, index futures 0.05%, commodity 0.08%) and no
pfgross: the usual re-pricing from 0.8% is only an estimate, and for trades this small it is wrong (0.99 for the shares Sell, measured 1.37)."""
import json
import os

import strategy_registry as sr

_FN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data", "indicator15_replay_20261231.json")
SOURCE = "scripts/indicator15_replay.py"


def build():
    import indicator15 as I
    import market_day as M
    C, A = sr.TradeCategory, sr.AssetClass
    d = json.load(open(_FN))
    res = d["results"]
    rows = ((I.T_SELL, res[I.T_SELL], A.EQUITY_INTRADAY, (C.SHORT_SELL,), "250 real-money stocks", "Real money inside every limit."),
            (I.T_BUY, res[I.T_BUY], A.EQUITY_INTRADAY, (C.BUY,), "250 real-money stocks", "Under 1: paper only (own table)."),
            (I.T_MCX, res[I.T_MCX], A.FUTURES, (C.COMMODITY,), "crude, gold, silver, natural gas", "Paper only until its own commodity option is tested above 1."),
            (M.T_I15N, res["index"], A.FUTURES, (C.FUTURES, C.OPTIONS), "NIFTY and BANKNIFTY together", "Real money inside every limit, a bought put when the future is refused."),
            (M.T_I15B, res["index"], A.FUTURES, (C.FUTURES, C.OPTIONS), "NIFTY and BANKNIFTY together", "Real money inside every limit, a bought put when the future is refused."))
    return [sr.StrategyDef(
        name=tag, asset_class=a, categories=c, timeframe="15m", status=sr.StrategyStatus.RESEARCH, entry_fn=None,
        metrics=sr.Metrics(pfnet=r["pfnet_traded"], pfgross=None, win_rate_pct=r["win_pct_traded"], n_trades=r["n"], avg_held_hrs=r["avg_held_hrs"], universe=u,
                           run_ref=f"{os.path.basename(_FN)}, {r['first_day']} to {r['last_day']}"),
        source=SOURCE,
        evidence=(f"PFnet {r['pfnet_traded']} at {r['traded_cost_pct']}% on all {r['n']} trades of {r['days']} days ({r['pfnet']} at 0.8%); right "
                  f"{r['right_pct']}% before costs; {r['pfnet_without_3_best_days']} without the 3 best days."),
        notes=f"{why} docs/STRATEGY_LEARNINGS.md 2026-12-31 (B-2281).") for tag, r, a, c, u, why in rows]
