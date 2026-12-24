"""Results of two research scripts of 23-Dec-2026 (registered pass or fail, B-1232): docs/research/oneil_market_ideas_20261223.py (B-503, B-510,
B-511, B-513, B-514, B-627) and docs/research/spread_pairs_20261223.py (B-443, B-444). Research rows, entry_fn=None, no real entry."""
import json
import os

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data")
SOURCES = {"ideas": "docs/research/oneil_market_ideas_20261223.py", "pairs": "docs/research/spread_pairs_20261223.py",
           "breadth": "scripts/breadth_lab.py (B-1535, 12 years)"}


def _load(name):
    try:
        with open(os.path.join(_DIR, name)) as f:
            return json.load(f)["results"]
    except Exception as e:  # noqa: BLE001 - a missing file must not stop the registry
        print(f"[REGISTRY] c20261223: {name}: {type(e).__name__}: {e}")
        return {}


def _ok(x):
    return x if x is not None and x < 99 else 0.0  # no losing or no winning trade: undefined, fail closed


def build():
    import strategy_registry as sr
    out, seen = [], {s.name for s in sr.REGISTRY}
    for kind, fname in (("ideas", "oneil_market_ideas_20261223.json"), ("pairs", "spread_pairs_20261223.json")):
        for tag, r in _load(fname).items():
            p = tag.split("__")
            if len(p) != 6 or tag in seen or not r.get("n"):
                continue
            seen.add(tag)
            pairs = kind == "pairs"
            cat = sr.TradeCategory.FUTURES if pairs else sr.TradeCategory.SHORT_SELL if p[2] == "short" else sr.TradeCategory.SWING
            hrs = r["avg_days"] * sr.market_hours_per_bar("1d") if r.get("avg_days") else None
            ref = "daily closes from the store, read 2026-12-23"
            out.append(sr.StrategyDef(
                name=tag, asset_class=sr.AssetClass.EQUITY_SWING, timeframe="1d", categories=(cat,), status=sr.StrategyStatus.RESEARCH, entry_fn=None,
                metrics=sr.Metrics(pfnet=_ok(r["pfnet_0.35pct"] if pairs else r["pfnet"]), pfgross=_ok(r["pfgross"]), win_rate_pct=r.get("win_pct"), n_trades=r["n"],
                                   avg_held_hrs=hrs, universe="two-leg futures pair" if pairs else "full NSE file and NIFTY daily", run_ref=ref),
                source=SOURCES[kind],
                evidence=(f"{ref}: PFnet {r['pfnet_0.35pct']} at 0.35% cost ({r['pfnet_0.2pct']} at 0.2%, {r['pfnet_0.8pct']} at 0.8%), n={r['n']}" if pairs else
                          f"{ref}: PFnet {r['pfnet']} at 0.8% cost, avg net {r['avg_net_pct']}%/trade, win {r['win_pct']}%, n={r['n']}"),
                notes="Research only, no real entry."))
    return out + _breadth(sr, seen)


def _breadth(sr, seen):
    """B-1535: market-breadth rules on NIFTY itself, 12 years of the bot's own swing list (scripts/breadth_lab.py, 23-Dec-2026). A name that an
    older, shorter run registered keeps its old figures; the new ones get __v2. The file gives no gross PFnet."""
    out = []
    for tag, r in _load("b1535_breadth_lab_12y_20261223.json").items():
        p = tag.split("__")
        if len(p) != 6 or not r.get("n"):
            continue
        name = tag if tag not in seen else tag[:-1] + "2"
        if name in seen:
            continue
        seen.add(name)
        stop = "no stop, so not tradeable as it is" if "atrnone" in p[4] else f"stop {p[4].split('_')[0][3:].replace('d', '.')} ATR"
        ref = "breadth rules on NIFTY daily, 12 years, read 2026-12-23"
        out.append(sr.StrategyDef(
            name=name, asset_class=sr.AssetClass.EQUITY_SWING, timeframe=p[3], categories=(sr.TradeCategory.SHORT_SELL if p[2] == "short" else sr.TradeCategory.SWING,),
            status=sr.StrategyStatus.RESEARCH, entry_fn=None,
            metrics=sr.Metrics(pfnet=_ok(r["pfnet"]), pfgross=None, win_rate_pct=r["win_pct"], n_trades=r["n"], avg_held_hrs=round(r["avg_held_bars"] * r["bar_hours"], 2),
                               universe="NIFTY daily, breadth of the bot's own swing list", run_ref=ref),
            source=SOURCES["breadth"],
            evidence=(f"{ref}: PFnet {r['pfnet']} at 0.8% cost, avg net {r['avg_net_pct']}%/trade, median {r['median_net_pct']}%, win {r['win_pct']}%, n={r['n']}; {stop}"),
            notes="Research only, no real entry. The run kept no gross figure."))
    return out
