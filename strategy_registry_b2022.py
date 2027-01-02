"""B-2022 daily strategy discovery (2026-12-16 IST; run 3 2026-12-21 adds index-gap option cells, View 6 research). Research entries only
(entry_fn=None, never wired): every cell is below the PFnet floor, so the gate stays closed. Raw results in
docs/backtest_data/b2022_secshock_5m_20261216.json. Proxy, not a main.py-function replay: a price shock (sector median move by
10:30 IST plus breadth) stands in for confirmed sector news, because no headline archive exists; universe is the 372-symbol 5m
archive, not the full NSE file. Viability derived at read time."""
import json
import os

import fno_gtt_paper
import fno_iv_families
import market_day
import oi_washout
import strategy_registry as sr

_PAPER_TAGS = {v["tag"]: v["view"] for v in
               fno_iv_families.V6 + fno_iv_families.V6_EVENT + fno_iv_families.V7_EVENT + fno_iv_families.V6_SHOCK + fno_iv_families.V7_SHOCK + fno_iv_families.V7_DEBIT + fno_iv_families.V7_CONDOR + fno_iv_families.V8 + fno_iv_families.V9}
_PAPER_TAGS.update({v["tag"]: 6 for v in fno_gtt_paper.VARIANTS})  # B-2101
_PAPER_TAGS.update({v["tag"]: v["view"] for v in oi_washout.VARIANTS})  # B-2123
_PAPER_TAGS.update({t: 8 for t in (market_day.T_HOLN, market_day.T_HOLB)})  # B-2315
_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data")
_FNS = ("b2022_secshock_5m_20261216.json",  # run 1: sector-shock proxy
        "b2022_ortrap_5m15m_20261217.json",  # run 2 (2026-12-17): failed opening-range breakout
        "b2022_idxgap_opt_20261221.json",  # run 3 (2026-12-21): index gap -> bought option (premium proxy), not wired
        "b2101_gtt_options_20261222.json",  # B-2101 (user 2026-12-22): GTT-style bought index options, View 6
        "b2123_fno_oi_20261222.json",  # run 4 (2026-12-22): futures OI, put/call ratio, futures premium; one cell in View 8
        "b2128_b2130_fno_20261222.json",  # book ideas (user 2026-12-22): OI at breakouts, futures premium; one cell in View 8 (B-2165)
        "b2136_industry_20261222.json",  # book idea B-2136: industry groups; not wired
        "b2218_expiry_drift_20261224.json",  # run 5 (2026-12-24): drift around the monthly expiry, rollover; two cells in View 8
        "b2240_month_turn_20261228.json",  # run 6 (2026-12-28): turn of the month, ranks across stock futures; two cells in View 8
        "b2265_breadth_20261230.json",  # run 7 (2026-12-30): days on which most F&O stocks moved the same way; two cells in View 8
        "b2314_events_20261231.json",  # run 8 (2026-12-31, also for 18, 23 and 29-Dec): world, VIX, streak and holiday events, Views 6, 7 and 8
        "b2343_sector_shock_20270101.json",  # run 9 (2027-01-01): a sector falls far more than NIFTY in a day, Views 6 to 9
        "b2352_books_20270101.json",  # books 13 to 16 (user 2027-01-01): two candle rules in View 8 (the option cells are in strategy_registry_b1801)
        "b2360_books_20270102.json",  # books 17 to 25 (user 2027-01-01): four candle rules of book 24 in View 8 (the option cells are in strategy_registry_b1801)
        "b2375_books_20270102.json",  # books 26 to 68 (user 2027-01-02): fifteen daily rules on stock futures in View 8
        "b2386_books_20270102.json",  # second pass over the 68 books (user 2027-01-02): other lengths, weekly and 4-hour candles, stock futures in View 8
        "b2075_iv_families_20261221.json")  # B-2075..B-2081 (user 2026-12-21): IV / VIX / Greeks families, Views 5-9, not wired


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
            if r.get("family") == "gtt_opt":
                out.append(_b2101_def(r, ref))
                continue
            if r.get("family") == "event_opt":
                out.append(_b2316_def(r, ref))
                continue
            if r.get("family") == "fno_oi":
                out.append(_b2123_def(r, ref))
                continue
            if r.get("family") == "industry_rs":
                out.append(_b2136_def(r, ref))
                continue
            if "family" in r:
                out.append(_b2075_def(r, ref))
                continue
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


# B-2075..B-2081 families (scripts/b2075_iv_families.py): family -> (category, asset class, backlog row, View)
_B2075 = {
    "news_ivgate": (sr.TradeCategory.BIDIRECTIONAL, sr.AssetClass.EQUITY_INTRADAY, "B-2075", 5),
    "gamma": (sr.TradeCategory.OPTIONS, sr.AssetClass.OPTIONS, "B-2076", 6),
    "gap_v6x": (sr.TradeCategory.OPTIONS, sr.AssetClass.OPTIONS, "B-2077", 6),
    "condor": (sr.TradeCategory.OPTIONS_MULTI, sr.AssetClass.OPTIONS, "B-2078", 7),
    "debit": (sr.TradeCategory.OPTIONS_MULTI, sr.AssetClass.OPTIONS, "B-2079", 7),
    "fut_vixdiv": (sr.TradeCategory.FUTURES, sr.AssetClass.FUTURES, "B-2080", 8),
    "fut_hedge_iv": (sr.TradeCategory.FUTURES, sr.AssetClass.FUTURES, "B-2081", 9),
}


REAL = {"postholiday__nifty__short__1d__sl0d45_sameday__v1", "ivrv_gamma__postholiday_none_c0945__long_opt__15m__atr4d0_close__v1"}


def _b2123_def(r, ref):
    use = (f"ACTIVE paper plan in View {_PAPER_TAGS[r['tag']]} (user 2026-12-22), PAPER ONLY, never a real entry."
           if r["tag"] in _PAPER_TAGS else "paper research only, not wired.")
    if r["tag"] in REAL:
        use = "ACTIVE paper plan in View 8 and real money inside every limit (B-2315, user 2026-12-31)."
    if r["tag"] in oi_washout.BOOK_TAGS:
        use = "ACTIVE paper plan in View 8 and real money, one lot of the stock future inside every limit (B-2369, user 2027-01-02)."
    return sr.StrategyDef(
        name=r["tag"], asset_class=sr.AssetClass.FUTURES, categories=(sr.TradeCategory.FUTURES,), timeframe="1d",
        status=sr.StrategyStatus.RESEARCH, entry_fn=None,
        metrics=sr.Metrics(pfnet=float(r["pfnet"]), pfgross=None, win_rate_pct=float(r["win_pct"]), n_trades=int(r["n"]),
                           avg_held_hrs=r["avg_hold_days"] * sr.TRADING_HOURS_PER_DAY, avg_held_bars=r["avg_hold_days"],
                           avg_held_raw_unit="1d bars",
                           universe=("F&O stocks" if r["grp"] == "stk" else "NIFTY+BANKNIFTY") + ", cash bars as futures proxy",
                           run_ref=ref),
        source=r.get("src", "docs/research/fno_oi_20261222.py (B-2123)"),
        evidence=(f"{ref}: PFnet {r['pfnet']} at 0.10% futures cost ({r['pf35']} at 0.35%), 2021-23 {r.get('pf_2123')}, 2024-26 "
                  f"{r.get('pf_2426')} (n {r['n_2426']}), avg net {r['avg_net_pct']}%/trade, win {r['win_pct']}%, n={r['n']}"),
        notes=(f"signal {r['sig']}, stop {r['k']} ATR, exit {r['exit']}, hold up to {r['hold']} days; best cell of its signal, so "
               f"PFnet is optimistic; {use}"))


def _b2316_def(r, ref):
    use = (f"ACTIVE paper plan in View {_PAPER_TAGS[r['tag']]}, PAPER ONLY, never a real entry." if r["tag"] in _PAPER_TAGS
           else "paper research only, not wired.")
    if r["tag"] in REAL:
        use = "ACTIVE paper plan in View 6 and real money inside every limit (B-2317, user 2026-12-31)."
    return sr.StrategyDef(
        name=r["tag"], asset_class=sr.AssetClass.OPTIONS,
        categories=(sr.TradeCategory.OPTIONS_MULTI if r["multi"] else sr.TradeCategory.OPTIONS,), timeframe="1d",
        status=sr.StrategyStatus.RESEARCH, entry_fn=None,
        metrics=sr.Metrics(pfnet=float(r["pfnet"]), pfgross=None, win_rate_pct=float(r["win_pct"]), n_trades=int(r["n"]), avg_held_hrs=None,
                           avg_held_bars=None, avg_held_raw_unit="", universe="NSE index options, exchange daily prices 2021-2026", run_ref=ref),
        source=r["src"],
        evidence=(f"{ref}: PFnet {r['pfnet']} in index points after 0.8% of the premium, 2021-23 {r['pf_2123']}, 2024-26 {r['pf_2426']} "
                  f"(n {r['n_2426']}), win {r['win_pct']}%, n={r['n']}"),
        notes=f"{r['sig']}; bought at the day's open, sold at the close; {use}")


def _b2136_def(r, ref):
    lng = r["dir"] == "long"
    return sr.StrategyDef(
        name=r["tag"], asset_class=sr.AssetClass.EQUITY_SWING,
        categories=(sr.TradeCategory.SWING if lng else sr.TradeCategory.SHORT_SELL,), timeframe="1d",
        status=sr.StrategyStatus.RESEARCH, entry_fn=None,
        metrics=sr.Metrics(pfnet=float(r["pfnet"]), pfgross=None, win_rate_pct=float(r["win_pct"]), n_trades=int(r["n"]),
                           avg_held_hrs=r["avg_hold_days"] * sr.TRADING_HOURS_PER_DAY, avg_held_bars=r["avg_hold_days"],
                           avg_held_raw_unit="1d bars", universe="2,253 NSE stocks with an industry, 20-day turnover above Rs 5 crore",
                           run_ref=ref),
        source=r["src"],
        evidence=(f"{ref}: PFnet {r['pfnet']} at 0.8% cost, 2016-21 {r['pf_1621']}, 2022-26 {r['pf_2226']}, 2024-26 {r['pf_2426']}, "
                  f"avg net {r['avg_net_pct']}%/trade, win {r['win_pct']}%, n={r['n']}"),
        notes=f"signal {r['sig']}, stop {r['k']} ATR, exit {r['exit']}, hold up to {r['hold']} days; best cell, paper research only, not wired.")


def _b2101_def(r, ref):
    use = ("ACTIVE paper plan in View 6 (user 2026-12-22), PAPER ONLY, never a real entry." if r["tag"] in _PAPER_TAGS
           else "paper research only, not wired.")
    p = r["pre_1h"]
    return sr.StrategyDef(
        name=r["tag"], asset_class=sr.AssetClass.OPTIONS, categories=(sr.TradeCategory.OPTIONS,), timeframe=r["tf"],
        status=sr.StrategyStatus.RESEARCH, entry_fn=None,
        metrics=sr.Metrics(pfnet=float(r["pfnet"]), pfgross=None, win_rate_pct=float(r["win_pct"]), n_trades=int(r["n"]),
                           avg_held_hrs=None, avg_held_bars=None, avg_held_raw_unit="",
                           universe="NIFTY+SENSEX premium proxy (session-clock BS, IV = prior-day India VIX)", run_ref=ref),
        source="scripts/b2101_gtt_options.py (B-2101)",
        evidence=(f"{ref}: 5m Sep-Dec 2026 PFnet {r['pfnet']}, newest 30% {r['pfnet_oos']}, n={r['n']}; 1h before 21-Sep-2026 PFnet "
                  f"{p['pfnet']}, without its best 2 trades {p['pf_ex_top2']}, n={p['n']}"),
        notes=("GTT-style: buy trigger, stop and target fixed when the order is written, no trailing, sold by 15:10 IST; "
               f"premium PROXY, {use}"))


def _b2075_def(r, ref):
    cat, asset, row, view = _B2075[r["family"]]
    use = (f"ACTIVE paper plan in View {_PAPER_TAGS[r['tag']]} (user 2026-12-22), PAPER ONLY, never a real entry."
           if r["tag"] in _PAPER_TAGS else "paper research only, not wired (wiring needs the user's yes).")
    uni = ("372-symbol 5m archive, stock open gap as the news proxy" if view == 5 else
           "NIFTY+SENSEX premium proxy (session-clock BS, IV = prior-day India VIX)")
    return sr.StrategyDef(
        name=r["tag"], asset_class=asset, categories=(cat,), timeframe=r.get("tf", "5m"),
        status=sr.StrategyStatus.RESEARCH, entry_fn=None,
        metrics=sr.Metrics(pfnet=float(r["pfnet"]), pfgross=None, win_rate_pct=float(r["win_pct"]),
                           n_trades=int(r["n"]), avg_held_hrs=None, avg_held_bars=None,
                           avg_held_raw_unit="", universe=uni, run_ref=ref),
        source=f"scripts/b2075_iv_families.py ({row})",
        evidence=f"{ref}: PFnet {r['pfnet']}, OOS {r.get('pfnet_oos')} (n_oos {r.get('n_oos')}), "
                 f"avg net {r['avg_net_pct']}%/trade, win {r['win_pct']}%, n={r['n']}",
        notes=(f"View {view} research ({row}): gate {r.get('gate', r.get('mode'))}, stop {r['stop']}, exit {r['exit']}; "
               f"premium/price PROXY, {use}"))

