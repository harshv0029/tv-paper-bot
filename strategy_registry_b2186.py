"""Research rows, entry_fn=None, never wired from here: harness runs on the stored market data of 23-Dec-2026 that GitHub Actions still
owed (scripts/run_on_store.py, scripts/store_replay.py): Elder pyramiding (B-742), signal-loss exit (B-740), 13-bar ADX (B-760),
%R triple screen (B-725), stop widening (B-566), flag breakout at 1d / 4h / 1h (B-617), brk20 short on F&O stocks (B-1453).
A tag that an earlier run already registered keeps its old row; the new numbers stay in the JSON."""
import json
import os

import strategy_registry as sr

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data")
FILE = os.path.join(_DIR, "b2186_store_runs_20261223.json")
FILES = (FILE, os.path.join(_DIR, "store_runs_20261224.json"),
         os.path.join(_DIR, "combo_stop_20261224.json"),
         os.path.join(_DIR, "store_runs_20261228.json"),
         os.path.join(_DIR, "store_runs_20261230.json"))  # third: B-2190, pair rules with a stop; second: B-604, B-726, B-926, B-931, B-951, B-1110, B-1190, B-1454, B-1531, B-1532; fourth: B-1483, B-1531
SOURCE = "stored-data runs of 23-Dec-2026 (B-2186)"


def build():
    seen = {s.name for s in sr.REGISTRY}
    return [x for f in FILES for x in _build(f, seen)]


def _build(file, seen):
    out = []
    try:
        d = json.load(open(file))
    except Exception as e:  # noqa: BLE001 - a missing file must not stop the registry
        print(f"[REGISTRY] b2186: {type(e).__name__}: {e}")
        return out
    for run in d["runs"]:
        ref = f"{run['script']} on market-data-v1, {run['period']}, {run['stocks']} stocks, cost {run.get('cost_pct', d['cost_pct'])}%"
        for tag, n, pf, gross, win, held, *more in run["rows"]:
            if tag in seen or pf is None:
                continue
            seen.add(tag)
            _fam, _var, side, tf, _p, _v = tag.split("__")
            ev = f"{ref}: PFnet {pf}, gross {gross}, win {win}%, n={n}, average hold {held} bars"
            if more:
                year, fit, tv = more
                ev += f"; [n, PFnet] by year {json.dumps(year)}, stop up to 4.6% {fit}, traded value under 1 / 1-10 / over 10 crore a day {tv}"
            out.append(sr.StrategyDef(
                name=tag, asset_class=sr.AssetClass.EQUITY_SWING, timeframe=tf, status=sr.StrategyStatus.RESEARCH, entry_fn=None,
                categories=(sr.TradeCategory.SHORT_SELL if side == "short" else sr.TradeCategory.SWING,),
                metrics=sr.Metrics(pfnet=float(pf), pfgross=gross, win_rate_pct=float(win), n_trades=int(n), avg_held_bars=float(held),
                                   avg_held_raw_unit=f"{tf} bars", universe=run.get("universe") or f"NSE full universe ({run['stocks']} stocks with data)", run_ref=ref),
                source=SOURCE, evidence=ev,
                notes=f"{run['row']}: research only, not wired." + (" Profit sits in stocks trading under Rs 1 crore a day." if run["row"] == "B-617" else "")))
    return out
