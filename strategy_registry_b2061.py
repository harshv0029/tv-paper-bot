"""Research rows, entry_fn=None, never wired from here; viability is derived at read time.
B-2061 / B-2062 (2026-12-18): support / resistance intraday rules (yesterday's high and low, first 15 minutes), 11 rule sets on
5m / 15m, every one of the 5,808 cells; none is above PFnet 1.00 (best 0.193).
B-2165 (2026-12-22): the futures open-interest signals bought as SHARES at 0.8% cost: per signal, hold and stop the best of 115
trail x target cells, with the median of those 115 beside it, because a best-of-many figure is optimistic."""
import json
import os

import strategy_registry as sr

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data")
SR_FILE, SHARE_FILE = "b2061_b2062_sr_intraday_20261218.json", "b2165_share_best_20261222.json"
SR_SOURCE = {"B-2061": "docs/research/sr_intraday_b2061_20261218.py (B-2061)", "B-2062": "docs/research/sr_intraday_b2062_20261218.py (B-2062)"}
SHARE_SOURCE = "docs/research/b2165_share_sweep_20261222.py (B-2165)"


def _sr_rows():
    for run in json.load(open(os.path.join(_DIR, SR_FILE)))["runs"]:
        for tag, n, pf, avg, win in run["rows"]:
            _fam, _var, side, tf, _p, _v = tag.split("__")
            yield sr.StrategyDef(
                name=tag, asset_class=sr.AssetClass.EQUITY_INTRADAY, timeframe=tf, status=sr.StrategyStatus.RESEARCH, entry_fn=None,
                categories=(sr.TradeCategory.SHORT_SELL if side == "short" else sr.TradeCategory.BUY,),
                metrics=sr.Metrics(pfnet=float(pf), pfgross=None, win_rate_pct=float(win), n_trades=int(n),
                                   universe=f"docs/intraday 5m archive, {run['days']} sessions (not the full NSE file)", run_ref=run["ref"]),
                source=SR_SOURCE[run["row"]],
                evidence=f"{run['ref']}: PFnet {pf} at 0.8% cost, avg net {avg}%/trade, win {win}%, n={n}",
                notes=f"{run['row']} intraday support / resistance research; entry at the signal bar's close; below floor, not wired.")


def _share_rows():
    d = json.load(open(os.path.join(_DIR, SHARE_FILE)))
    for r in d["rows"]:
        yield sr.StrategyDef(
            name=r["tag"], asset_class=sr.AssetClass.EQUITY_SWING, categories=(sr.TradeCategory.SWING,), timeframe="1d",
            status=sr.StrategyStatus.RESEARCH, entry_fn=None,
            metrics=sr.Metrics(pfnet=float(r["pfnet"]), pfgross=None, win_rate_pct=float(r["win_pct"]), n_trades=int(r["n"]),
                               avg_held_hrs=round(r["avg_hold_days"] * sr.TRADING_HOURS_PER_DAY, 3), avg_held_bars=r["avg_hold_days"],
                               avg_held_raw_unit="1d bars", universe="NSE F&O stocks, shares at the next open", run_ref=d["ref"]),
            source=SHARE_SOURCE,
            evidence=(f"{d['ref']}: PFnet {r['pfnet']} at 0.8% cost, 2021-23 {r['pf_2123']}, 2024-26 {r['pf_2426']}, avg net {r['avg_net_pct']}%/trade, "
                      f"{r['ret_per_day_pct']}% a day, win {r['win_pct']}%, n={r['n']}; median of the {r['cells']} trail x target cells {r['median_pf']}"),
            notes=(f"signal {r['sig']}, stop {r['stop']} (average {r['avg_stop_pct']}% away), trail {r['trail']}, target {r['tgt']}R (0 = none), out after "
                   f"{r['hold']} days; research only, not wired: at 1% risk today's free cash can size stops up to about 4.6% only."))


def build():
    out, seen = [], {s.name for s in sr.REGISTRY}
    for rows in (_sr_rows, _share_rows):
        try:
            for s in rows():
                if s.name not in seen:
                    seen.add(s.name)
                    out.append(s)
        except Exception as e:  # noqa: BLE001 - a missing file must not stop the registry
            print(f"[REGISTRY] b2061 {rows.__name__}: {type(e).__name__}: {e}")
    return out
