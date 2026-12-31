"""B-2308: UT Bot Alerts and Linear Regression Candles (utbot.py), metrics from docs/research/utbot_linreg_20261231.py over the stored candles, all days
together. Index, commodity, currency and 1h / 4h share rows hold the PFnet MEASURED at the cost of what is traded and no pfgross (as B-2281)."""
import strategy_registry as sr

SOURCE = "docs/research/utbot_linreg_20261231.py"
_H = {"15m": .25, "1h": 1.0, "4h": 3.1, "1d": 6.25}


def hours(r) -> float:
    """Clock hours held: a trade kept overnight counts nights and weekends, as every swing row does."""
    x = r["metrics"]["avg_held_candles"] * _H[r["tf"]]
    return round(x if r["same_day"] else 24 * 1.45 * x / 6.25, 1)


def build():
    import utbot as B
    C, A = sr.TradeCategory, sr.AssetClass
    out = []
    for tag, r in B.RULES.items():
        m, share, swing, short = r["metrics"], r["group"] == "shares", tag in B.SWING, r["side"] == "short"
        cat = (C.FUTURES if short else C.SWING) if share else {"commodity": C.COMMODITY, "currency": C.CURRENCY}.get(r["group"], C.FUTURES)
        cats = (cat, C.OPTIONS) if tag in B.INDEX and short and r["same_day"] else (cat,)
        out.append(sr.StrategyDef(
            name=tag, asset_class=A.EQUITY_SWING if share and not short else A.FUTURES, categories=cats, timeframe=r["tf"], status=sr.StrategyStatus.RESEARCH, entry_fn=None,
            metrics=sr.Metrics(pfnet=m["pfnet"] if swing else m["pfnet_traded"], pfgross=m["pfgross"] if swing else None, win_rate_pct=m["win_pct_traded"],
                               n_trades=m["n"], avg_held_hrs=hours(r), universe={"shares": "250 real-money stocks", "^NSEI": "NIFTY", "^NSEBANK": "BANKNIFTY",
                                                                                 "commodity": "gold, silver, crude, natural gas (world prices)",
                                                                                 "currency": "rupee-dollar rate"}[r["group"]],
                               run_ref=f"docs/utbot_rules.json, {r['from']} to {r['to']}"),
            source=SOURCE,
            evidence=(f"PFnet {m['pfnet_traded']} at {m['cost_pct']}% on {m['n']} trades of {m['days']} days ({m['pfnet']} at 0.8%); right {m['right_pct']}% before "
                      f"costs; {m['pf_without_3_best_days']} without the 3 best days. The best of 210 stop / exit mixes, {r['passed']} of them passed 1."),
            notes=f"{B.say(tag)}; {B.sl_text(tag)}. " + ("Real money inside every limit and the user's View 1 numbers." if swing or tag in B.INDEX else "Paper only.")))
    return out
