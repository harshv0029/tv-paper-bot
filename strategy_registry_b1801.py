"""B-1801 View 7 multi-leg index options, PAPER forward test (user 2026-12-01). One StrategyDef per fno_multileg
variant. No backtest exists (no free intraday option-premium history); judged on the paper record net of 0.8%."""
import fno_multileg as fml
import strategy_registry as sr

_DESC = {"dspread": "debit vertical: buys the View 6 parent's leg when it enters, sells the same type {k} strikes "
                    "further OTM",
         "lstrad": "long ATM straddle (CE + PE) when the combined premium breaks its own 15-min high",
         "lstrang": "long strangle {k} strikes out each side on the same 15-min premium breakout",
         "ifly": "iron butterfly: sell ATM CE + PE, buy wings {k} strikes out, 10:00-13:00 IST, index within +-0.5%, "
                 "straddle premium below its 15-min high",
         "sstrang": "sold strangle at equal premium (about 0.2% of the index each); when one leg is 3x the other, book the cheap "
                    "leg and sell a new one at the expensive leg's premium (B-2252)"}
_SSTRANG_EV = ("Daily-close backtest on NSE/BSE index options 2021 to Dec-2026, net of 0.8%% per leg: PFnet %s "
               "(docs/STRATEGY_LEARNINGS.md 2026-12-29, B-2252). With bought wings the edge is gone (about 1.0).")
_SSTRANG_PF = {"weekly": "1.38 (877 trades)", "monthly10": "1.90 (230)", "wcall_mput": "1.41 (586)", "weekly_monthly": "1.48 (1,107)"}


def build():
    out = []
    for v in fml.VARIANTS:
        if v.get("iv"):
            continue  # B-2078 / B-2079 cells: registered with their research metrics by strategy_registry_b2022
        d = _DESC[v["structure"]].format(k=v["k"])
        if v["structure"] == "sstrang":
            ex = "stop at a loss of 2x the premium collected, else the expiry day"
        elif v["structure"] == "ifly":
            d += {"all": "", "expday": "; expiry day only", "weekly": "; NIFTY + SENSEX only"}[v["filter"]]
            ex = "profit 30% of credit, loss 1x credit, hold 60 min"
        else:
            ex = (f"trail {int(v['trail'] * 100)}% of the net value" if v.get("trail") else
                  f"target +{int(v['target'] * 100)}%") + f", hold {v['hold_min']} min"
        out.append(sr.StrategyDef(
            name=v["tag"], asset_class=sr.AssetClass.OPTIONS, categories=(sr.TradeCategory.OPTIONS_MULTI,),
            timeframe="5m", status=sr.StrategyStatus.RESEARCH, entry_fn=None, metrics=None,
            source="fno_multileg.VARIANTS (B-1801, View 7)",
            evidence=_SSTRANG_EV % _SSTRANG_PF[v["kind"]] if v["structure"] == "sstrang" else (
                      "No published intraday multi-leg backtest with numbers (research 2026-12-01, "
                      "docs/VIEW7_MULTILEG_DESIGN.md); View 6's 01-Dec record motivates it (62% of entries never "
                      "rose 1%; cheap legs did best). Hypothesis only until the paper record says otherwise."),
            notes=f"ACTIVE paper plan. {d}. Exit: {ex}, out by 15:10 IST{' on expiry day' if v['structure'] == 'sstrang' else ''}. Net of 0.8% on every leg. PAPER ONLY."))
    return out
