"""B-2022 daily strategy discovery (2026-12-16 IST; run 3 2026-12-21 adds index-gap option cells, View 6 research). Research entries only
(entry_fn=None, never wired): every cell is below the PFnet floor, so the gate stays closed. Raw results in
docs/backtest_data/b2022_secshock_5m_20261216.json. Proxy, not a main.py-function replay: a price shock (sector median move by
10:30 IST plus breadth) stands in for confirmed sector news, because no headline archive exists; universe is the 372-symbol 5m
archive, not the full NSE file. Viability derived at read time."""
import json
import os

import strategy_registry as sr

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data")
_FNS = ("b2022_secshock_5m_20261216.json",  # run 1: sector-shock proxy
        "b2022_ortrap_5m15m_20261217.json",  # run 2 (2026-12-17): failed opening-range breakout
        "b2022_idxgap_opt_20261221.json")  # run 3 (2026-12-21): index gap -> bought option (premium proxy), not wired


def build():
    out, seen = [], {x.name for x in sr.REGISTRY}
    for fn in _FNS:
        out.extend(_build_one(fn, seen))
    return out


def _build_one(fn, seen):
    out = []
    try:
        d = json.load(open(os.path.join(_DIR, fn)))
    except Exception:
        return out
    ref = d.get("ref", "B-2022")
    for r in d.get("rows", []):
        try:
            name = r["tag"]
            if name in seen:
                continue
            seen.add(name)
            opt = name.startswith("idxgap_opt__")
            cat = (sr.TradeCategory.OPTIONS if opt else
                   sr.TradeCategory.SHORT_SELL if r["dir"] == "short" else sr.TradeCategory.BUY)
            out.append(sr.StrategyDef(
                name=name, asset_class=sr.AssetClass.OPTIONS if opt else sr.AssetClass.EQUITY_INTRADAY,
                categories=(cat,), timeframe=r.get("tf", "5m"),
                status=sr.StrategyStatus.RESEARCH, entry_fn=None,
                metrics=sr.Metrics(pfnet=float(r["pfnet"]), pfgross=None, win_rate_pct=float(r["win_pct"]),
                                   n_trades=int(r["n"]), avg_held_hrs=None, avg_held_bars=None, avg_held_raw_unit="",
                                   universe=("NIFTY+SENSEX option premium proxy (session-clock BS, IV 0.13)" if opt
                                             else "372-symbol 5m archive (proxy)"), run_ref=ref),
                source=("scripts/b2022_idxgap_options.py (B-2073)" if opt else f"scratch {fn} (B-2022 daily discovery)"),
                evidence=f"{ref}: PFnet {r['pfnet']}, avg net {r['avg_net_pct']}%/trade, win {r['win_pct']}%, n={r['n']}",
                notes=(f"{r['mode']} an index open gap >= {r.get('gap_min_pct')}%, otm {r.get('otm')}, stop {r['stop']}, exit "
                       f"{r['exit']}, OOS PFnet {r.get('pfnet_oos')} (n_oos {r.get('n_oos')}); premium PROXY, research only, "
                       f"not wired (B-2073)." if opt else
                       f"{r['mode']} on a {r['shock']} sector shock, ATR k {r['atr_k']}, target {r['target_r']}R; below floor, never wired."
                       if "mode" in r else
                       f"failed opening-range (09:15-09:45) break, close back inside within {r['win']} bar(s); stop {r['stop']}, "
                       f"exit {r['exit']}; below floor, never wired.")))
        except Exception:
            continue
    return out
