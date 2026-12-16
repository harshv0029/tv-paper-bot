"""B-2022 daily strategy discovery (2026-12-16 IST): sector-news-shock proxy cells for View 5 (news). Research entries only
(entry_fn=None, never wired): every cell is below the PFnet floor, so the gate stays closed. Raw results in
docs/backtest_data/b2022_secshock_5m_20261216.json. Proxy, not a main.py-function replay: a price shock (sector median move by
10:30 IST plus breadth) stands in for confirmed sector news, because no headline archive exists; universe is the 372-symbol 5m
archive, not the full NSE file. Viability derived at read time."""
import json
import os

import strategy_registry as sr

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data")
_FN = "b2022_secshock_5m_20261216.json"


def build():
    out, seen = [], {x.name for x in sr.REGISTRY}
    try:
        d = json.load(open(os.path.join(_DIR, _FN)))
    except Exception:
        return out
    ref = d.get("ref", "B-2022")
    for r in d.get("rows", []):
        try:
            name = r["tag"]
            if name in seen:
                continue
            seen.add(name)
            cat = sr.TradeCategory.SHORT_SELL if r["dir"] == "short" else sr.TradeCategory.BUY
            out.append(sr.StrategyDef(
                name=name, asset_class=sr.AssetClass.EQUITY_INTRADAY, categories=(cat,), timeframe="5m",
                status=sr.StrategyStatus.RESEARCH, entry_fn=None,
                metrics=sr.Metrics(pfnet=float(r["pfnet"]), pfgross=None, win_rate_pct=float(r["win_pct"]),
                                   n_trades=int(r["n"]), avg_held_hrs=None, avg_held_bars=None, avg_held_raw_unit="",
                                   universe="372-symbol 5m archive (proxy)", run_ref=ref),
                source="scratch b2022_shock.py (B-2022 daily discovery)",
                evidence=f"{ref}: PFnet {r['pfnet']}, avg net {r['avg_net_pct']}%/trade, win {r['win_pct']}%, n={r['n']}",
                notes=f"{r['mode']} on a {r['shock']} sector shock, ATR k {r['atr_k']}, target {r['target_r']}R; below floor, never wired."))
        except Exception:
            continue
    return out
