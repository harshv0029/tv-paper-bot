"""B-2266: shares after a broad day (breadth_shares.py), metrics from scripts/breadth_shares_replay.py: the live list and stop functions over the
stored daily candles of the 250 real-money stocks, 2016 to 2026."""
import json
import os

import breadth_shares as B
import strategy_registry as sr

_FN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data", "breadth_shares_replay_20261230.json")
SOURCE = "scripts/breadth_shares_replay.py"
_SAY = {
    "fall": "70% of the stocks fell on two sessions running: the 5 with the least overnight less daytime gain, bought 09:20 to 10:15, 2.5 x ATR stop "
            "(at most 5%), out 15:10 IST. On 1-hour candles 2024-2026 (28 days): 1.22 bought at 09:15, 1.16 at 10:15, both sold 15:15. Held 3 days it loses.",
    "rise": "90% of the stocks rose in one session: the 20 nearest their 250-day high, delivery, 2.5 x ATR stop, sold after 10 sessions. Only 18 days "
            "in 11 years, 2022 below 1; at 85% instead of 90% about 1.3."}


def build():
    res = json.load(open(_FN))
    out = []
    for side, tag in B.TAGS.items():
        r = res["results"][tag]
        out.append(sr.StrategyDef(
            name=tag, asset_class=sr.AssetClass.EQUITY_INTRADAY if side == "fall" else sr.AssetClass.EQUITY_SWING,
            categories=(sr.TradeCategory.BUY if side == "fall" else sr.TradeCategory.SWING,), timeframe="1d",
            status=sr.StrategyStatus.RESEARCH, entry_fn=None,
            metrics=sr.Metrics(pfnet=r["pfnet"], pfgross=r["pfgross"], win_rate_pct=r["win_pct"], n_trades=r["n"], avg_held_hrs=r["avg_held_hrs"],
                               universe=f"{res['symbols']} real-money stocks", run_ref=f"{os.path.basename(_FN)}, {res['first_day']} to {res['last_day']}"),
            source=SOURCE,
            evidence=(f"PFnet {r['pfnet']} at 0.8%, {r['pfnet_traded']} at {r['traded_cost_pct']}%; {r['n']} trades on {r['days']} days, "
                      f"{r['pfnet_without_3_best_days']} without the 3 best days. Today's stock list, so past results look better than they were."),
            notes=_SAY[side]))
    return out + _market_day() + _freefall() + _book_shares() + _book_index()


_BK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data", "b2367_books_real_20270102.json")
_BK2 = os.path.join(os.path.dirname(_BK), "b2376_books_shares_20270102.json")
_BK3 = os.path.join(os.path.dirname(_BK), "b2387_books_shares_20270102.json")
_BIX = os.path.join(os.path.dirname(_BK), "b2377_books_index_20270102.json")
BOOK_SOURCE = "docs/research/books_17_25/sharerep.py (B-2368)"
BOOK2_SOURCE = "docs/research/books_26_68/stock_rules.py (B-2376)"
BOOK3_SOURCE = "docs/research/books_second_pass/stock_rules2.py (B-2387)"
BOOK_INDEX_SOURCE = "docs/research/books_26_68/index_rules.py (B-2374, B-2377)"


def _book_shares():
    """B-2368: the buy rules of books 14 and 24 on shares (book_shares.py); B-2376: those of books 26 to 68."""
    import book_shares as K
    out = []
    for fn, src, first, tag, r in [(f, s, d, t, r) for f, s, d in ((_BK, BOOK_SOURCE, "2020-08"), (_BK2, BOOK2_SOURCE, "2016-01"), (_BK3, BOOK3_SOURCE, "2016-01")) for t, r in json.load(open(f))["shares"].items()]:
        out.append(sr.StrategyDef(
            name=tag, asset_class=sr.AssetClass.EQUITY_SWING, categories=(sr.TradeCategory.SWING,), timeframe="1d", status=sr.StrategyStatus.RESEARCH, entry_fn=None,
            metrics=sr.Metrics(pfnet=r["pf80"], pfgross=None, win_rate_pct=100 * r["win80"], n_trades=r["n"], avg_held_hrs=round(24 * 1.45 * r["hold"] + 3, 1),
                               universe="250 real-money stocks", run_ref=f"{os.path.basename(fn)}, {first} to 2026-12"),
            source=src,
            evidence=(f"{K.SAY[K.SWING[tag]]}. PFnet {r['pf80']:.2f} at 0.8%, {r['pf35']:.2f} at 0.35%, {r['n']} trades; bought at 10:15 instead of the open "
                      f"{'not measured' if r['late']['pf80'] is None else format(r['late']['pf80'], '.2f')} since 2024. Today's stock list, so past results look better than they were."),
            notes=f"{K.PLAN[tag][0]:g} x ATR stop, sold after {K.PLAN[tag][1]} sessions. docs/STRATEGY_LEARNINGS.md 2027-01-01 and 2027-01-02."))
    return out


def _book_index():
    """B-2374 / B-2377: the daily index rules of books 46 to 68 (book_index.py), one lot of the index future, PFnet at its own 0.05% cost."""
    import book_index as K
    out = []
    for tag, r in json.load(open(_BIX))["results"].items():
        x, p = K.INDEX[tag], r.get("put")
        put = f" The at-the-money put on the same days 2021-26: {p['pfnet']:.2f} on {p['n']} trades{', so it stands in when the future is refused' if x['put'] else ', too few or under 1.23, so no put stands in'}." if p else ""
        out.append(sr.StrategyDef(
            name=tag, asset_class=sr.AssetClass.FUTURES, categories=(sr.TradeCategory.FUTURES, sr.TradeCategory.OPTIONS) if x["put"] else (sr.TradeCategory.FUTURES,),
            timeframe="1d", status=sr.StrategyStatus.RESEARCH, entry_fn=None,
            metrics=sr.Metrics(pfnet=r["pfnet"], pfgross=None, win_rate_pct=r["win_pct"], n_trades=r["n"], avg_held_hrs=r["avg_held_hrs"], universe=x["u"],
                               run_ref=f"{os.path.basename(_BIX)}, {r['first_day']} to {r['last_day']}"),
            source=BOOK_INDEX_SOURCE,
            evidence=(f"{x['say']}. PFnet {r['pfnet']:.2f} at 0.05%, {r['n']} trades; to 2017 {r['pf_to2017']:.2f}, since 2018 {r['pf_2018_26']:.2f}, "
                      f"without the 3 best {r['without_3_best']:.2f}, worst trade {r['worst_pct']}%."),
            notes=f"{x['atr_k']:g} x ATR stop, out {'the same day' if not x['hold'] else 'after %d sessions' % x['hold']}.{put} docs/STRATEGY_LEARNINGS.md 2027-01-02."))
    return out


_MD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data", "market_day_replay_20261230.json")
MARKET_DAY_SOURCE = "scripts/market_day_replay.py"


def _market_day():
    """B-2267 freefall days, B-2268 days NIFTY makes a higher high, B-2269 NIFTY with India VIX (market_day.py). Shares carry the 0.8% PFnet like every
    share row; an index future is stored at its own 0.05% cost, said so in the evidence."""
    import market_day as M
    C, A = sr.TradeCategory, sr.AssetClass
    res, out = json.load(open(_MD))["results"], []
    for tag in M.ALL_TAGS:
        if tag not in res:      # B-2281: strategy_registry_b2281.py
            continue
        r, late = res[tag], res.get(tag + "|late")
        rule = M.SHARES.get(tag) or M.SWINGS.get(tag) or M.INDEX[tag]
        index = tag in M.INDEX
        cats = ((C.FUTURES, C.OPTIONS) if rule.get("put") else (C.FUTURES,)) if index else (C.SWING,) if tag in M.SWINGS else \
            (C.BUY,) if rule["side"] == "long" else (C.SHORT_SELL,)
        days = f"{r['days']} days, {r['pfnet_without_3_best_days']} without the 3 best days"
        out.append(sr.StrategyDef(
            name=tag, asset_class=A.FUTURES if index else A.EQUITY_SWING if tag in M.SWINGS else A.EQUITY_INTRADAY, categories=cats,
            timeframe=tag.split("__")[3], status=sr.StrategyStatus.RESEARCH, entry_fn=None,
            metrics=sr.Metrics(pfnet=r["pfnet_traded"] if index else r["pfnet"], pfgross=r["pfgross"], win_rate_pct=r["win_pct_traded"] if index else r["win_pct"],
                               n_trades=r["n"], avg_held_hrs=r["avg_held_hrs"], universe=rule["u"] if index else "250 real-money stocks",
                               run_ref=f"{os.path.basename(_MD)}, {r['first_day']} to {r['last_day']}"),
            source=MARKET_DAY_SOURCE,
            evidence=f"{M.SAY[rule['event']]}. PFnet {r['pfnet_traded']} at {r['traded_cost_pct']}% ({r['pfnet']} at 0.8%), {r['n']} trades on {days}"
                     + (f"; bought or sold at 10:15 instead of the open {late['pfnet_traded']} on {late['days']} days since 2024" if late else "") + ".",
            notes="docs/STRATEGY_LEARNINGS.md 2026-12-30 (B-2267, B-2268, B-2269)."))
    return out


_FF = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data", "b2267_freefall_index_mirror_20261230.csv")
FREEFALL_SOURCE = "docs/research/freefall_index_and_mirror_20261230.py"
FREEFALL = {   # name -> (cell of the results file, what it says); first look, not wired: market_day.py trades the replayed versions
    "freefall__nifty_down1pct_trail__short__1h__sl0d45_eod__v1": ("NIFTY short 0.01 hold0 trail 0.5", "the same with a trailing 0.45% stop"),
    "freefall__down80_weakest5__long__1h__atr2d5_eod__v1": ("BUY weakest 0.8 5 2.5", "80% of the stocks down: buy the 5 hardest hit, out the same day"),
    "freefall__down90_weakest5__long__1h__atr2d5_eod__v1": ("BUY weakest 0.9 5 2.5", "90% of the stocks down: buy the 5 hardest hit, out the same day"),
}


def _freefall():
    """B-2267 (user 2026-12-30: short strategies for a freefall day): the cells above 1, at their own cost, Jan-2024 to Dec-2026."""
    import csv
    rows = {r["cell"]: r for r in csv.DictReader(open(_FF))}
    out = []
    for name, (cell, say) in FREEFALL.items():
        r, buy = rows[cell], cell.startswith("BUY")
        out.append(sr.StrategyDef(
            name=name, asset_class=sr.AssetClass.FUTURES if not buy else sr.AssetClass.EQUITY_INTRADAY,
            categories=(sr.TradeCategory.BUY if buy else sr.TradeCategory.FUTURES,), timeframe="1h", status=sr.StrategyStatus.RESEARCH, entry_fn=None,
            metrics=sr.Metrics(pfnet=float(r["pf_at_0d8" if buy else "pf"]), pfgross=float(r["pfgross"]), win_rate_pct=float(r["win_at_0d8" if buy else "win"]), n_trades=int(r["n"]), avg_held_hrs=3.5,
                               universe="250 real-money stocks" if buy else "NIFTY", run_ref=os.path.basename(_FF)),
            source=FREEFALL_SOURCE,
            evidence=(f"{say}. PFnet {r['pf']} at {'0.10' if buy else '0.05'}% cost, {r['wo3']} without the 3 best days, {r['days']} days; "
                      f"2024 {r['y24']}, 2025 {r['y25']}, 2026 {r['y26']}."),
            notes="Not wired: shown to the user 2026-12-30 (B-2267)."))
    return out
