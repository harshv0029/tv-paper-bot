"""B-1536: the breakaway / continuation / fade gap rules (scripts/elder_macd_dirgap_research.py) replayed on the stored bars, full NSE list, with
the bot's own stops and exits (scripts/b1599_port_replay.py --families gaps, 1d 2016 to 2026 and 4h 2024 to 2026). Every one of the 2,200
cells is in docs/backtest_data/b1536_gap_rules_20261223.csv.gz; rows here are every cell above 1.00 and the best cell of each rule that has
none. entry_fn=None: the daily ones trade on paper through share_paper.py. Viability is derived at read time."""
import csv
import gzip
import os

import strategy_registry as sr

FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data", "b1536_gap_rules_20261223.csv.gz")
SOURCE = "scripts/b1599_port_replay.py (B-1536)"
RUN = "stored-data replay 2026-12-23 (scripts/b1599_port_replay.py --families gaps, full NSE list, 0.8% cost)"


def chosen():
    """(rows above 1.00) + (the best row of a rule, direction and candle with none above)."""
    num = lambda x: float(x) if x else None  # noqa: E731
    rules = {}
    with gzip.open(FILE, "rt") as f:
        for r in csv.DictReader(f):
            p = r["tag"].split("__")
            rest = "_".join(x for x in p[4].split("_") if not x.startswith(("atr", "exit")))
            rules.setdefault((*p[:4], rest), []).append({"tag": r["tag"], "tf": p[3], "short": p[2] == "short", "n": int(r["n"]), **{k: num(r[k]) for k in (
                "pfnet", "pfgross", "win_pct", "avg_held_bars", "pfnet_later", "pfnet_over_10cr_a_day")}})
    out = []
    for some in rules.values():
        some = [r for r in some if r["pfnet"] is not None]
        good = [r for r in some if r["pfnet"] > 1]
        out += [dict(r, cells=len(some), above=len(good)) for r in good or [max(some, key=lambda r: r["pfnet"])]]
    return out


def build():
    try:
        rows = chosen()
    except Exception as e:  # noqa: BLE001 - a missing file must not stop the registry
        print(f"[REGISTRY] b1536: {type(e).__name__}: {e}")
        return []
    seen = {s.name for s in sr.REGISTRY}
    return [sr.StrategyDef(
        name=r["tag"], asset_class=sr.AssetClass.EQUITY_SWING, timeframe=r["tf"], categories=(sr.TradeCategory.SHORT_SELL if r["short"] else sr.TradeCategory.SWING,),
        status=sr.StrategyStatus.RESEARCH, entry_fn=None, source=SOURCE,
        metrics=sr.Metrics(pfnet=r["pfnet"], pfgross=r["pfgross"], win_rate_pct=r["win_pct"], n_trades=r["n"], avg_held_hrs=round(r["avg_held_bars"] * sr.market_hours_per_bar(r["tf"]), 2),
                           avg_held_bars=r["avg_held_bars"], avg_held_raw_unit=f"{r['tf']} bars", universe="full NSE file, 2411 stocks (1d) / 2475 (4h)", run_ref=RUN),
        evidence=(f"{RUN}: PFnet {r['pfnet']}, n={r['n']}, later part ({'2024 on' if r['tf'] == '1d' else 'Jul-2025 on'}) {r['pfnet_later']}, "
                  f"stocks over Rs 10 crore a day {r['pfnet_over_10cr_a_day']}"),
        notes=f"{r['above']} of {r['cells']} stop x exit cells of this rule are above 1.00; the best of many cells flatters.") for r in rows if r["tag"] not in seen]
