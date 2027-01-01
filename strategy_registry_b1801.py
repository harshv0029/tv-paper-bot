"""B-1801 View 7 multi-leg index options, PAPER forward test (user 2026-12-01). One StrategyDef per fno_multileg
variant. No backtest exists (no free intraday option-premium history); judged on the paper record net of 0.8%."""
import json
import os

import fno_book_paper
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


_BOOK_SHAPE = {"putladder": "put ladder: buys the put at the index, sells one half a straddle below and one a whole straddle below",
               "put1x2": "put ratio: buys the put at the index, sells two a whole straddle below",
               "revironfly": "reverse iron butterfly: buys the call and put at the index, sells the wings a whole straddle out",
               "strangle05": "sells the call and the put half a straddle out", "straddle": "sells the call and the put at the index",
               "collar": "collar: future bought, put half a straddle below bought, call half a straddle above sold",
               "covcall": "covered call: future bought, call half a straddle above sold",
               "put05": "sells the put half a straddle below", "put1": "sells the put a whole straddle below",
               "jade": "sells the put and the call half a straddle out and buys the call a whole straddle out",
               "covcallitm": "covered call: future bought, call half a straddle below the index sold",
               "callspreadput": "buys the call at the index, sells the call and the put a whole straddle out",
               "callratioput": "buys the call at the index, sells two calls and one put a whole straddle out",
               "futput": "future bought with a put half a straddle below", "riskrev": "buys the call and sells the put half a straddle out"}
_BOOK_FILTER = {None: "every time", "ivmad": "only while the options' implied volatility is above the index's own", "up": "only while the index is rising",
                "pop5": "only when the index rose over 2% in 5 sessions", "dip5": "only when the index fell over 2% in 5 sessions"}
_BOOK_TIME = {"half": "out after half the sessions", "tm3": "out 3 sessions before expiry"}


def _book_defs():
    """B-2352: the cells of books 13, 15 and 16, with the replay of the shipped functions as their backtest."""
    bt = {}
    for ref, f in (("B-2352", "b2352_books_20270101.json"), ("B-2360", "b2360_books_20270102.json")):
        try:
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data", f)
            bt.update({r["tag"]: dict(r, ref=ref) for r in json.load(open(path))["options"]})
        except Exception:  # noqa: BLE001 - a missing file leaves the rows without numbers, never without rows
            continue
    try:
        real = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data", "b2367_books_real_20270102.json")))["options_real_stop_1x"]
    except Exception:  # noqa: BLE001
        real = {}
    out = []
    for v in fno_book_paper.variants():
        r = bt.get(v["tag"])
        ex = ", ".join(x for x in (v["tp"] and f"profit at {v['tp']:.0%} of the base", v["sl"] and f"stop at a loss of {v['sl']:.0%} of the base", _BOOK_TIME.get(v["time"]),
                                   v["hedge"] and f"defence: a future when the index is {v['hedge']:g} straddle from its entry level, dropped when it is back", "else the expiry day") if x)
        out.append(sr.StrategyDef(
            name=v["tag"], asset_class=sr.AssetClass.OPTIONS, categories=(sr.TradeCategory.OPTIONS_MULTI,), timeframe="1d",
            status=sr.StrategyStatus.RESEARCH, entry_fn=None,
            metrics=None if r is None else sr.Metrics(
                pfnet=float(r["pfnet"]), pfgross=None, win_rate_pct=float(r["win_pct"]), n_trades=int(r["n"]), avg_held_hrs=r["avg_hold_days"] * sr.TRADING_HOURS_PER_DAY,
                avg_held_bars=r["avg_hold_days"], avg_held_raw_unit="1d bars", universe="NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY options, exchange settlement 2021-2026", run_ref=r["ref"]),
            source="docs/research/books_17_25/wired.py (B-2360)" if r and r["ref"] == "B-2360" else "docs/research/books_13_16/wired.py (B-2352)",
            evidence="no backtest file" if r is None else (f"{r['ref']}: PFnet {r['pfnet']} after 0.8% of every premium, 2021-23 {r['pf_2123']}, 2024-26 {r['pf_2426']} (n {r['n_2426']}), "
                                                           f"win {r['win_pct']}%, n={r['n']}, worst trade {r['worst_index_pct']}% of the index; no crash year in the data"),
            notes=f"ACTIVE in View 7; real through fo_book_real.py inside every limit (B-2367), PFnet {real.get(v['kind'], {}).get('pfnet')} with the real side's all-day stop. {_BOOK_SHAPE[v['shape']]}, {v['dte']} days before expiry, {_BOOK_FILTER[v['filter']]}. Exit: {ex}."))
    return out


def build():
    out = _book_defs()
    for v in fml.VARIANTS:
        if v["structure"] == fno_book_paper.STRUCTURE:
            continue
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
