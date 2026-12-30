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
                    "leg and sell a new one at the expensive leg's premium (B-2252)",
         "ratio3": "ratio spread, weekly expiry: buy 1, sell 1 0.6% further out, sell 3 1.6% further out (B-2257)",
         "osale": "sells one weekly option worth about 0.1% of the index (B-2258)",
         "stkstr": "sold strangle on a stock's monthly options (about 0.2% of the share price each), 10 sessions before expiry, 60 most traded stocks; "
                   "in the last half hour a leg worth 3x the other has the cheap leg booked and sold again at its premium (B-2259)"}
_STKSTR_EV = ("The shipped code replayed on daily NSE stock-option prices 2022 to Dec-2026, stop checked with each option's own intraday high (5% slippage), "
              "net of 0.8%: PFnet 1.59, 3,144 trades, 95% 1.18 to 2.10, each year above 1 (docs/backtest_data/stkstrangle_replay_run_20261230.json, B-2259).")
_SSTRANG_EV = ("Daily-close backtest on NSE/BSE index options 2021 to Dec-2026, net of 0.8%% per leg: PFnet %s "
               "(docs/STRATEGY_LEARNINGS.md 2026-12-29, B-2252). With bought wings the edge is gone (about 1.0).")
_SSTRANG_PF = {"weekly": "1.38 (877 trades)", "monthly10": "1.90 (230)", "wcall_mput": "1.41 (586)", "weekly_monthly": "1.48 (1,107)"}

_RATIO_EV = ("Daily-close backtest on NSE/BSE index options 2021 to 28-Dec-2026, stop checked with the index high/low, net of 0.8%% per leg: "
             "PFnet %s (docs/STRATEGY_LEARNINGS.md 2026-12-29, B-2257). As the user's commentary told it (NIFTY calls, 5 sessions) 0.89.")
_RATIO_PF = {"put3": "2.02 (460 trades)", "call_nifty3": "1.24 (309)", "call_sensex4": "1.39 (151)"}

_OSALE_EV = ("Backtest on NSE/BSE index options 2021 to 28-Dec-2026, stop checked with the option's own intraday high (5%% slippage), net of 0.8%%: "
             "PFnet %s (docs/STRATEGY_LEARNINGS.md 2026-12-29, B-2258). As the user's commentary told it (NIFTY call to expiry) 0.91, hedged 0.71.")
_OSALE_PF = {"nifty_call3": "1.36 (308 trades)", "sensex_call5": "1.75 (150)", "nifty_put2": "1.42 (308)"}


def build():
    out = []
    for v in fml.VARIANTS:
        if v.get("iv"):
            continue  # B-2078 / B-2079 cells: registered with their research metrics by strategy_registry_b2022
        d = _DESC[v["structure"]].format(k=v["k"])
        if v["structure"] == "sstrang":
            ex = "stop at a loss of 2x the premium collected, else the expiry day"
        elif v["structure"] == "stkstr":
            ex = "stop at a loss of 2x the premium collected, confirmed news on the stock, else 4 sessions before expiry"
        elif v["structure"] == "ratio3":
            d += f"; {'puts' if v['right'] == 'PE' else 'calls'}, {' and '.join(v['underlyings'])}, {v['sessions']} sessions before expiry"
            ex = "the index at the break-even beyond the 3 sold strikes, else the expiry day"
        elif v["structure"] == "osale":
            d += f"; {v['underlying']} {'put' if v['right'] == 'PE' else 'call'}, " + ("sold on the previous expiry day" if v["when"] == "expiry_day" else f"{v['when']} sessions before expiry")
            ex = "stop at 3x the premium, at 1.5x once it has halved by a day's end, else the expiry day"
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
            evidence=_STKSTR_EV if v["structure"] == "stkstr" else _SSTRANG_EV % _SSTRANG_PF[v["kind"]] if v["structure"] == "sstrang" else _RATIO_EV % _RATIO_PF[v["kind"]] if v["structure"] == "ratio3" else _OSALE_EV % _OSALE_PF[v["kind"]] if v["structure"] == "osale" else (
                      "No published intraday multi-leg backtest with numbers (research 2026-12-01, "
                      "docs/VIEW7_MULTILEG_DESIGN.md); View 6's 01-Dec record motivates it (62% of entries never "
                      "rose 1%; cheap legs did best). Hypothesis only until the paper record says otherwise."),
            notes=f"ACTIVE paper plan. {d}. Exit: {ex}, out by 15:10 IST{' on expiry day' if v['structure'] in ('sstrang', 'ratio3', 'osale') else ' that day' if v['structure'] == 'stkstr' else ''}. Net of 0.8% on every leg. PAPER ONLY."))
    return out
