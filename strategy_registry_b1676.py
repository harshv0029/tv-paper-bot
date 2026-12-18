"""B-1676 (user 2026-11-23): PAPER-only most-active index option momentum, run in-process on the View 6 (B-1675) data.
No result yet, so metrics=None (viability can't be judged; never wired). Real-money wiring needs the user's yes plus
pooled PFnet > 1.00. Per-category coverage: options (single-leg index long CE/PE) only."""
import strategy_registry as sr

TAG = "fno_mostactive_momo__top3_max_gain__long_opt__5m__trail2__v1"
STRICT_TAG = "fno_mostactive_momo__top3_max_gain_strictsenti__long_opt__5m__trail2__v1"  # B-1677
OIG_TAG = "fno_mostactive_momo__top3_max_gain_oigreeks__long_opt__5m__trail2__v1"  # B-1681
STRICT_OIG_TAG = "fno_mostactive_momo__top3_max_gain_strictsenti_oigreeks__long_opt__5m__trail2__v1"  # B-1686
V2_TAG = "fno_mostactive_momo__mtfmomo_oibuild_greeks_ivrel__long_opt__5m__trail2__v1"  # B-1714
V3_TAG = "fno_mostactive_momo__fast5m_idxconfirm_delta_ivrel__long_opt__5m__trail2_hold15__v1"  # B-1715 (retired)
V3B_TAG = "fno_mostactive_momo__fast5m_idxconfirm_delta_ivrel_alldte__long_opt__5m__trail2_hold15__v1"  # B-1717: ACTIVE
V3B_T5_TAG = "fno_mostactive_momo__fast5m_idxconfirm_delta_ivrel_alldte__long_opt__5m__trail5_hold15__v1"  # B-1718
V4_T12_TAG = "fno_mostactive_momo__trendday_pullback5m_delta_ivrel_alldte__long_opt__5m__trail12_tgt12_hold15__v1"  # B-1728
V4_T5_TAG = "fno_mostactive_momo__trendday_pullback5m_delta_ivrel_alldte__long_opt__5m__trail5_tgt12_hold15__v1"  # B-1728
V4NB_TAG = "fno_mostactive_momo__trendday_nobreadth_pullback5m_delta_ivrel_alldte__long_opt__5m__trail12_tgt12_hold15__v1"  # B-1744
V4NBW_TAG = ("fno_mostactive_momo__trendday_nobreadth_pullback5m_delta_ivrel_alldte_0930to1430__long_opt__5m__"
             "trail12_tgt12_hold15__v1")  # B-1744
ATMC_TAG = "fno_atmchain_momo__atm10_mom5m15m_idxconfirm_delta_ivrel__long_opt__5m__trail2_hold15__v1"  # B-1757
ATMCL_TAG = "fno_atmchain_momo__atm10_mom5m15m_idxconfirm_delta_ivrel_lev40__long_opt__5m__trail2_hold15__v1"  # B-1771
ATMCL_GRID = (("trail5_hold15", "5% trail from entry trailing the peak, 15-min hold"),  # B-1772
              ("trail2_hold30", "2% trail, 30-min hold"), ("trail5_hold30", "5% trail, 30-min hold"),
              ("trail5_tgt12_hold30", "5% trail, +12% fixed target, 30-min hold"))
RETIRED_V3 = ("RETIRED 2026-11-25 before deploy, 0 trades (B-1717, user: include expiry-day contracts, the 2% max SL "
              "then trail caps the loss; replaced by " + V3B_TAG + "). ")
RETIRED_V2 = ("RETIRED 2026-11-25 before deploy, 0 trades (B-1715, user: trades exit within 15 min, do not wait for "
              "1 h; research first): replaced by the fast 5-15 min plan. ")
RETIRED_V1 = ("RETIRED 2026-11-25 (B-1714, user: research OI/Greeks/% change and plan the paper entry): 0 entries in "
              "its run (one largest-day-% candidate per scan, OI build blank on Kotak rows). ")
RETIRED = "RETIRED 2026-11-23 (B-1686, user: one strategy = strict sentiment + OI/Greeks): no new entries. "


def _build_base():
    return [sr.StrategyDef(
        name=TAG, asset_class=sr.AssetClass.OPTIONS, categories=(sr.TradeCategory.OPTIONS,), timeframe="5m",
        status=sr.StrategyStatus.RESEARCH, entry_fn=None, metrics=None,
        source="main.py _fno_momo_step (B-1676), PAPER forward test on NSE most-active index options",
        evidence="Paper forward test only (fno_momo_paper_trades, /fno-momo-paper); no backtest yet.",
        notes=(RETIRED + "Every 5 min 09:30-14:30 IST: top 3 index options by contracts traded per index, largest positive "
               "% change; enter long if CE: index and NIFTY up / PE: both down. Exits: trailing SL 2% of premium from "
               "peak, out of top 3 or sentiment flip, forced 15:15 IST. Net of 0.8% cost. PAPER ONLY."),
    ), sr.StrategyDef(
        name=STRICT_TAG, asset_class=sr.AssetClass.OPTIONS, categories=(sr.TradeCategory.OPTIONS,), timeframe="5m",
        status=sr.StrategyStatus.RESEARCH, entry_fn=None, metrics=None,
        source="main.py _fno_momo_sentiment_strict (B-1677), PAPER forward test beside B-1676 v1",
        evidence="Paper forward test only (fno_momo_paper_trades tag column, /fno-momo-paper?tag=); no backtest yet.",
        notes=(RETIRED + "B-1676 with a strict ENTRY gate (user 2026-11-23): index and NIFTY day change >= 0.25% in the trade "
               "direction, index beyond its day open, NIFTY 50 breadth >= 1.5x, INDIA VIX up < 5% for a CE. Missing "
               "datum = no entry. Exits as v1 (2% trail). PAPER ONLY."),
    ), sr.StrategyDef(
        name=OIG_TAG, asset_class=sr.AssetClass.OPTIONS, categories=(sr.TradeCategory.OPTIONS,), timeframe="5m",
        status=sr.StrategyStatus.RESEARCH, entry_fn=None, metrics=None,
        source="main.py _fno_momo_oi_greeks_gate (B-1681), PAPER forward test beside B-1676/B-1677",
        evidence="Paper forward test only; no backtest possible yet (no free intraday option history).",
        notes=(RETIRED + "B-1676 basic sentiment plus an OI + Greeks ENTRY gate (user 2026-11-23 'use OI and Greeks'): the "
               "contract's OI rising with its premium (long buildup, not short covering), Black-Scholes delta from the "
               "premium's own implied vol in 0.30-0.65, theta decay <= 15% of the premium per day. Missing datum = no "
               "entry. Exits as v1 (2% trail). PAPER ONLY."),
    ), sr.StrategyDef(
        name=STRICT_OIG_TAG, asset_class=sr.AssetClass.OPTIONS, categories=(sr.TradeCategory.OPTIONS,), timeframe="5m",
        status=sr.StrategyStatus.RESEARCH, entry_fn=None, metrics=None,
        source="main.py _fno_momo_step gate strict_oigreeks (B-1686), the single PAPER strategy",
        evidence="Paper forward test only; no intraday backtest possible yet (no free intraday option history).",
        notes=(RETIRED_V1 + "Was the active paper strategy (user 2026-11-23). Every 5 min 09:30-14:30 IST: top 3 index options by "
               "contracts traded per index, largest positive % change, not expiring today. Buy only if ALL hold: strict "
               "sentiment (index and NIFTY >= 0.25% in the trade direction, index beyond its day open, NIFTY breadth "
               ">= 1.5x, VIX up < 5% for a CE) AND OI rising with premium (long buildup) AND delta 0.30-0.65 AND theta "
               "<= 15% of premium per day. Missing datum = no entry. Exits: 2% stop from entry trailing the peak, out of "
               "top 3 or sentiment flip, forced 15:15 IST. Net of 0.8% cost. PAPER ONLY."),
    ), sr.StrategyDef(
        name=V2_TAG, asset_class=sr.AssetClass.OPTIONS, categories=(sr.TradeCategory.OPTIONS,), timeframe="5m",
        status=sr.StrategyStatus.RESEARCH, entry_fn=None, metrics=None,
        source="main.py _fno_momo_pick_v2 / _fno_momo_v2_skip (B-1714), the single PAPER strategy",
        evidence="Paper forward test only; replay on the per-minute View 6 tape (B-1687) once enough days exist.",
        notes=(RETIRED_V2 + "Every 5 min 09:30-14:30 IST, EVERY top-5 index option by "
               "contracts traded per index is checked; buy the one with the largest 15-min premium rise that passes ALL: "
               "not expiring today; strict sentiment (index and NIFTY >= 0.25% in the trade direction, index beyond its "
               "day open, NIFTY breadth >= 1.5x, VIX up < 5% for a CE); premium rising over 5 min AND 15 min, 1 h not "
               "falling, 5-min rise <= 10% (no chasing); long build-up (premium up with OI up; Kotak rows use OI change "
               "since first seen today); delta 0.35-0.65; >= 2 days to expiry; theta <= 15% of premium per day; IV <= "
               "1.25x the index's median IV. Missing datum = no entry. Exits: 2% stop trailing the peak, out of the top "
               "5 or sentiment flip, forced 15:15 IST. Net of 0.8% cost. PAPER ONLY."),
    ), sr.StrategyDef(
        name=V3_TAG, asset_class=sr.AssetClass.OPTIONS, categories=(sr.TradeCategory.OPTIONS,), timeframe="5m",
        status=sr.StrategyStatus.RESEARCH, entry_fn=None, metrics=None,
        source="main.py _fno_momo_pick_v3 / _fno_momo_v3_skip (B-1715), the single PAPER strategy",
        evidence="Paper forward test only; replay on the per-minute View 6 tape (B-1687) once enough days exist.",
        notes=(RETIRED_V3 + "Was the active paper strategy (user 2026-11-25: exits within 15 min, research-based). Every 5 min, in "
               "09:30-11:15 and 13:15-14:30 IST only (mid-day reversal zone skipped), EVERY top-5 index option by "
               "contracts traded is checked; buy the largest 5-min premium rise that passes ALL: not expiring today; "
               "strict sentiment (trend day); the index moved >= 0.05% in the trade direction over 5 min; premium up "
               "over 5 min but <= 10%; 15-min rise <= 20% (unknown does not block); premium >= Rs 20; delta 0.40-0.60; "
               "IV <= 1.25x the index median. OI recorded, not a gate. Exits: 2% stop trailing the peak, 15-min time "
               "stop, out of the top 5 or sentiment flip, forced 15:15 IST. Net of 0.8% cost. PAPER ONLY."),
    ), sr.StrategyDef(
        name=V3B_TAG, asset_class=sr.AssetClass.OPTIONS, categories=(sr.TradeCategory.OPTIONS,), timeframe="5m",
        status=sr.StrategyStatus.RESEARCH, entry_fn=None, metrics=None,
        source="main.py _fno_momo_pick_v3(allow_expiry=True) / _fno_momo_v3_skip (B-1717), the single PAPER strategy",
        evidence="Paper forward test only; replay on the per-minute View 6 tape (B-1687) once enough days exist.",
        notes=("THE active paper strategy (user 2026-11-25: include expiry-day contracts, the 2% max SL then trail "
               "caps the loss). As " + V3_TAG + " but expiring-today contracts are checked too. Every 5 min, in "
               "09:30-11:15 and 13:15-14:30 IST only, EVERY top-5 index option by contracts traded is checked; buy the "
               "largest 5-min premium rise that passes ALL: strict sentiment (trend day); the index moved >= 0.05% in "
               "the trade direction over 5 min; premium up over 5 min but <= 10%; 15-min rise <= 20% (unknown does not "
               "block); premium >= Rs 20; delta 0.40-0.60; IV <= 1.25x the index median. OI recorded, not a gate. "
               "Exits: 2% stop trailing the peak, 15-min time stop, out of the top 5 or sentiment flip, forced 15:15 "
               "IST. Net of 0.8% cost. PAPER ONLY."),
    ), sr.StrategyDef(
        name=V3B_T5_TAG, asset_class=sr.AssetClass.OPTIONS, categories=(sr.TradeCategory.OPTIONS,), timeframe="5m",
        status=sr.StrategyStatus.RESEARCH, entry_fn=None, metrics=None,
        source="main.py FNO_MOMO_VARIANTS[1] (B-1718), paper twin of " + V3B_TAG,
        evidence="Paper forward test only, compared trade for trade with the 2% twin.",
        notes=("ACTIVE paper twin (user 2026-11-25: test a wider trail along with 2%, show both results). The SAME "
               "entry rule as " + V3B_TAG + "; the only difference is the trailing SL: 5% below the peak premium "
               "instead of 2%. All other exits identical (15-min time stop, out of the top 5, sentiment flip, forced "
               "15:15 IST). Net of 0.8% cost. PAPER ONLY."),
    ), sr.StrategyDef(
        name=V4_T12_TAG, asset_class=sr.AssetClass.OPTIONS, categories=(sr.TradeCategory.OPTIONS,), timeframe="5m",
        status=sr.StrategyStatus.RESEARCH, entry_fn=None, metrics=None,
        source="main.py FNO_MOMO_VARIANTS[2] / _fno_momo_v4_skip (B-1728)",
        evidence="Paper forward test; B-1727 replay (docs/FNO_V3_ASSUMPTION_EVIDENCE.md) is the prior.",
        notes=("ACTIVE paper plan (user 2026-11-25: short moves only, quick entry, quick exit, single leg; B-1727 study). "
               "Every 5 min, in 09:30-11:15 and 13:15-14:30 IST only, every top-5 index option by contracts traded is "
               "checked; buy the largest 5-min premium change that passes ALL: strict sentiment (trend day); the index "
               "moved >= 0.05% AGAINST the trade direction over the last 5 min (a pullback on a trend day); premium "
               ">= Rs 20; delta 0.40-0.60; IV <= 1.25x the index median. Expiry-day contracts included. Exits: 12% stop trailing the peak, +12% profit target, 15-min time stop, out of the top 5 or sentiment flip, forced 15:15 IST. "
               "Evidence: B-1727 89-day 5-min replay, synthetic premiums, gap-aware stops: PF 1.05 (n=278) for 12%/12%, "
               "but the edge came from the thin FINNIFTY proxy and was unstable across halves. Net of 0.8% cost. "
               "PAPER ONLY."),
    ), sr.StrategyDef(
        name=V4_T5_TAG, asset_class=sr.AssetClass.OPTIONS, categories=(sr.TradeCategory.OPTIONS,), timeframe="5m",
        status=sr.StrategyStatus.RESEARCH, entry_fn=None, metrics=None,
        source="main.py FNO_MOMO_VARIANTS[3] (B-1728), paper twin of " + V4_T12_TAG,
        evidence="Paper forward test, compared trade for trade with the 12% twin.",
        notes=("ACTIVE paper plan (user 2026-11-25: short moves only, quick entry, quick exit, single leg; B-1727 study). "
               "Every 5 min, in 09:30-11:15 and 13:15-14:30 IST only, every top-5 index option by contracts traded is "
               "checked; buy the largest 5-min premium change that passes ALL: strict sentiment (trend day); the index "
               "moved >= 0.05% AGAINST the trade direction over the last 5 min (a pullback on a trend day); premium "
               ">= Rs 20; delta 0.40-0.60; IV <= 1.25x the index median. Expiry-day contracts included. Exits: 5% stop trailing the peak, +12% profit target, 15-min time stop, out of the top 5 or sentiment flip, forced 15:15 IST. "
               "Evidence: B-1727 89-day 5-min replay, synthetic premiums, gap-aware stops: PF 1.05 (n=278) for 12%/12%, "
               "but the edge came from the thin FINNIFTY proxy and was unstable across halves. Net of 0.8% cost. "
               "PAPER ONLY."),
    ), sr.StrategyDef(
        name=V4NB_TAG, asset_class=sr.AssetClass.OPTIONS, categories=(sr.TradeCategory.OPTIONS,), timeframe="5m",
        status=sr.StrategyStatus.RESEARCH, entry_fn=None, metrics=None,
        source="main.py FNO_MOMO_VARIANTS[4] / _fno_momo_v4_skip(breadth=False) (B-1744), twin of " + V4_T12_TAG,
        evidence="Paper forward test; B-1744 90-day replay row mood|no_breadth (docs/fno_view6_row_ablation.json).",
        notes=("ACTIVE paper twin (user 2026-11-26 'build both a and b'). As " + V4_T12_TAG + " but the strict mood "
               "check drops the breadth >= 1.5x part (index and NIFTY >= 0.25% with the trade, index past its open, "
               "VIX rise < 5% for CE still apply). Replay 16-Jul..25-Nov, synthetic premiums: PF 1.11 net (n=358, 74 "
               "days) vs 1.07 (n=284) live rule; edge FINNIFTY-led (NIFTY 0.76, BANKNIFTY 0.90). Net of 0.8% cost. "
               "PAPER ONLY."),
    ), sr.StrategyDef(
        name=V4NBW_TAG, asset_class=sr.AssetClass.OPTIONS, categories=(sr.TradeCategory.OPTIONS,), timeframe="5m",
        status=sr.StrategyStatus.RESEARCH, entry_fn=None, metrics=None,
        source="main.py FNO_MOMO_VARIANTS[5] / _fno_momo_v4_skip(breadth=False, FNO_V4_WIDE_WINDOWS) (B-1744)",
        evidence="Paper forward test; B-1744 90-day replay row mood|no_breadth_no_windows.",
        notes=("ACTIVE paper twin (user 2026-11-26 'build both a and b'). As " + V4NB_TAG + " and entries allowed "
               "09:30-14:30 IST straight through (no 11:15-13:15 midday gap). Replay: PF 1.02 net (n=562, 78 days); "
               "first half 0.87, second half 1.10, so weaker and less stable than the breadth-only twin. Net of 0.8% "
               "cost. PAPER ONLY."),
    )]


RETIRED_X = ("RETIRED 2026-11-26, 0 paper trades (B-1732, user 'Yes implement': the pullback plan skips expiry-day "
             "contracts; replaced by the _noexp tag of the same rule). ")
NOEXP = {V4_T12_TAG: ("[2]", "1.21 (n=270), H1 1.16, H2 1.25"), V4_T5_TAG: ("[3]", "1.07 (n=293), H1 1.17, H2 1.01"),
         V4NB_TAG: ("[4]", "1.25 (n=343), H1 1.02, H2 1.36"), V4NBW_TAG: ("[5]", "1.11 (n=536), H1 0.77, H2 1.30")}


def _noexp_name(tag):
    return tag.replace("_alldte_0930to1430__", "_noexp_0930to1430__").replace("_alldte__", "_noexp__")


def build():
    """B-1732: the four pullback tags are retired and each gets a _noexp twin (expiry-day contracts skipped)."""
    import dataclasses
    out = []
    for d in _build_base():
        if d.name in NOEXP:
            idx, pf = NOEXP[d.name]
            out.append(dataclasses.replace(d, notes=RETIRED_X + d.notes))
            out.append(dataclasses.replace(
                d, name=_noexp_name(d.name),
                source="main.py FNO_MOMO_VARIANTS" + idx + " (B-1732), replaces " + d.name,
                evidence="Paper forward test; B-1732 90-day replay with expiry-day contracts skipped.",
                notes=("ACTIVE paper plan (user 2026-11-26 'Yes implement', B-1732). The same rule as " + d.name +
                       " except contracts expiring today are skipped (skipped_expiry_day). Replay 16-Jul..25-Nov, "
                       "synthetic premiums, net of 0.8% cost: PF " + pf + ". PAPER ONLY.")))
        else:
            out.append(d)
    out.append(sr.StrategyDef(
        name=ATMC_TAG, asset_class=sr.AssetClass.OPTIONS, categories=(sr.TradeCategory.OPTIONS,), timeframe="5m",
        status=sr.StrategyStatus.RESEARCH, entry_fn=None, metrics=None,
        source="main.py FNO_MOMO_VARIANTS gate atmchain_v1 / _fno_momo_pick_atmc / _fno_atmc_skip (B-1757)",
        evidence="Paper forward test only; replay on the per-minute ATM-chain tape (B-1688) once enough days exist.",
        notes=("ACTIVE paper plan (user rule 'Single-leg option candidate universe', B-1757). Every 5 min 09:30-14:30 "
               "IST, EVERY index's ATM +-10 strike legs (CE and PE, nearest expiry, from the tape's cached chain, no "
               "new fetch) are checked; buy the single best leg across all indices by score (5-min premium change + "
               "15-min change / 3) that passes ALL: fresh quote (premium moved within 5 min, B-1750); >= 1000 "
               "contracts traded; index day direction confirms the type (CE: index and NIFTY up; PE: both down); "
               "premium up over 5 min AND 15 min; |delta| 0.35-0.65; IV not above the same-type ATM leg's IV. Exits: "
               "2% stop from entry trailing the peak, 15-min time stop, sentiment flip, frozen quote, forced 15:15 "
               "IST; never the most-active rank exit. Net of 0.8% cost. PAPER ONLY."),
    ))
    out.append(sr.StrategyDef(
        name=ATMCL_TAG, asset_class=sr.AssetClass.OPTIONS, categories=(sr.TradeCategory.OPTIONS,), timeframe="5m",
        status=sr.StrategyStatus.RESEARCH, entry_fn=None, metrics=None,
        source="main.py FNO_MOMO_VARIANTS gate atmchain_v1 min_leverage 40 / _fno_atmc_leverage (B-1771)",
        evidence=("View 6 paper tape 30-Nov (34 unique entries): legs with leverage < 40 (monthly BANKNIFTY/FINNIFTY/"
                  "MIDCPNIFTY, ~29 DTE) n=23, 4 wins, -60.2% summed net, avg peak +0.8%; leverage >= 40 (weekly "
                  "NIFTY/SENSEX, 1-3 DTE) n=11, 6 wins, +47.4%. One day, CE only: paper twin to confirm."),
        notes=("Twin of " + ATMC_TAG + " with one extra entry check: leverage = |delta| x spot / premium >= 40 "
               "(premium % move per 1% index move), else skipped_low_leverage. Same exits. PAPER ONLY."),
    ))
    out = _atm10_move(out)  # B-1777
    out += _u5_grid()  # B-1780
    out += _b1798_grid()  # B-1798
    out += _b1835_b1836()  # B-1835 / B-1836
    out += _b1866_grid()  # B-1866
    out += _b1891_grid()  # B-1891
    out += _b1867_news_grid()  # B-1867
    out += _b1926_grid()  # B-1926
    out += _b2052_grid()  # B-2052 / B-2053
    out = [dataclasses.replace(d, notes=REACTIVATED_X + d.notes) if "RETIRED" in (d.notes or "") else d
           for d in out]  # B-1778
    for knob, desc in ATMCL_GRID:  # B-1772 exit grid on the lev40 twin
        out.append(sr.StrategyDef(
            name=ATMCL_TAG.replace("__trail2_hold15__", f"__{knob}__"), asset_class=sr.AssetClass.OPTIONS,
            categories=(sr.TradeCategory.OPTIONS,), timeframe="5m", status=sr.StrategyStatus.RESEARCH, entry_fn=None,
            metrics=None, source="main.py FNO_ATMCL_GRID / FNO_MOMO_VARIANTS gate atmchain_v1 min_leverage 40 (B-1772)",
            evidence=("30-Nov View 6 tape: trail5 beat trail2 at observed fills (fast5m -2.7 vs -3.2), 2% stops filled "
                      "~1.2 pts under the stop, weekly winners still rising at the 15-min exit; practitioner sources: "
                      "stops outside premium noise, ~30-min time stop, fixed target for scalps. No backtest yet: paper."),
            notes=("Same entry as " + ATMCL_TAG + "; exit changed: " + desc + ". Net of 0.8% cost. PAPER ONLY.")))
    return out


ATM10_RETIRED_X = ("2026-11-30 (B-1777, user 'Yes' to moving the most-traded variants to ATM +-10): has an "
                   "fno_atmchain_momo__atm10_ twin; both run side by side (B-1778). ")
REACTIVATED_X = ("ACTIVE AGAIN 2026-11-30 (B-1778, user 'do not retire any trade as of now ... all of them are marked "
                 "active'): runs as its own PAPER variant for the View 6 daily net P&L matrix. Earlier note: ")


def _atm10_moved(name):
    return name.startswith("fno_mostactive_momo__") and (("fast5m" in name and "_alldte__" in name) or "_noexp" in name)


def _atm10_move(out):
    """B-1777: each of the six active most-active tags is retired and gets an ATM +-10 universe twin (same rules)."""
    import dataclasses
    res = []
    for d in out:
        if _atm10_moved(d.name):
            res.append(dataclasses.replace(d, notes=ATM10_RETIRED_X + d.notes))
            res.append(dataclasses.replace(
                d, name=d.name.replace("fno_mostactive_momo__", "fno_atmchain_momo__atm10_"),
                source="main.py FNO_MOMO_ATM10_TWINS universe atm10 (B-1777), replaces " + d.name,
                evidence="Paper forward test only (new candidate universe; no replay yet).",
                notes=("ACTIVE paper plan (user 2026-11-30 23:15 IST, B-1777). The same entry checks, ranking and exits "
                       "as " + d.name + ", but candidates are every index's ATM +-10 strike legs (CE and PE, nearest "
                       "expiry, the tape's cached chain) instead of NSE's most-active top 5; never the most-active "
                       "rank exit. Net of 0.8% cost. PAPER ONLY.")))
        else:
            res.append(d)
    return res


U5_SIGNALS = (("mom5m15m_idxdir_delta_ivatm", "premium up over 5 AND 15 min, index day direction confirms the type, "
               "|delta| 0.35-0.65, IV <= the ATM leg's; best score 5m + 15m/3 (atmchain_v1)"),
              ("fast5m_idxconfirm_delta_ivrel", "fast_v3 checks: strict trend day, index >= 0.05% in 5 min with the "
               "type, 5-min premium rise, delta 0.40-0.60, IV vs index median"),
              ("trendday_nobreadth_pullback5m_delta_ivrel", "pullback_v4 no-breadth checks: trend day, buy the 5-min "
               "index pullback (B-1744 replay PF 1.11)"))
U5_EXITS = (("trail2_hold15", "2% trail, 15-min hold"), ("trail5_hold30", "5% trail, 30-min hold"),
            ("trail5_tgt12_hold30", "5% trail, 12% target, 30-min hold"))


def _u5_grid():
    """B-1780: 3 signals x 2 leverage filters x 3 exits on the ATM +-10 + top-5 most-active union universe (PAPER)."""
    out = []
    for sig, sdesc in U5_SIGNALS:
        for lsuf, ldesc in (("", "no leverage filter"), ("_lev40", "leverage |delta| x spot / premium >= 40")):
            for ex, edesc in U5_EXITS:
                out.append(sr.StrategyDef(
                    name=f"fno_atm10top5_momo__{sig}{lsuf}__long_opt__5m__{ex}__v1", asset_class=sr.AssetClass.OPTIONS,
                    categories=(sr.TradeCategory.OPTIONS,), timeframe="5m", status=sr.StrategyStatus.RESEARCH,
                    entry_fn=None, metrics=None, source="main.py FNO_MOMO_U5_GRID universe atm10_top5 (B-1780)",
                    evidence=("Paper factorial grid (user 2026-11-30). Priors: 30-Nov tape (ATM universe +23% vs "
                              "most-active -3..-23%; leverage >= 40 legs +47% vs < 40 -60%), B-1744 replay, B-1772 "
                              "exit research. No replay on this universe yet."),
                    notes=("ACTIVE paper plan. Candidates: every index's ATM +-10 legs (CE+PE, nearest expiry) plus its "
                           "top-5 most-active contracts, deduped; premium must be rising. Entry: " + sdesc + "; " +
                           ldesc + ". Exit: " + edesc + ", sentiment flip, stale quote, 15:15 forced; never the "
                           "most-active rank exit. Entries 09:15-15:10 IST. Net of 0.8% cost. PAPER ONLY.")))
    return out


B1798_KNOBS = (("prem50", "premium <= Rs50"), ("prem150", "premium <= Rs150"),
               ("1000to1300", "entries 10:00-13:00 IST only"), ("weekly", "NIFTY and SENSEX legs only"),
               ("expday", "only legs expiring today (0-DTE)"),
               ("brk15", "premium above its own 15-min high (premium breakout confirms)"),
               ("prem150_1000to1300_brk15", "premium <= Rs150, 10:00-13:00 IST, premium above its 15-min high"),
               ("weekly_prem150_1000to1300", "NIFTY/SENSEX only, premium <= Rs150, 10:00-13:00 IST"))
B1798_BASES = (("mom5m15m_idxdir_delta_ivatm_lev40", "trail2_hold15", "2% trail, 15-min hold", None),
               ("trendday_nobreadth_pullback5m_delta_ivrel_lev40", "trail5_hold30", "5% trail, 30-min hold",
                ("brk15", "1000to1300")))


def _b1798_grid():
    """B-1798: leg-filter knobs on the two best 01-Dec paper bases (PAPER)."""
    out = []
    for sig, ex, edesc, only in B1798_BASES:
        for k, kdesc in B1798_KNOBS:
            if only and k not in only:
                continue
            out.append(sr.StrategyDef(
                name=f"fno_atm10top5_momo__{sig}_{k}__long_opt__5m__{ex}__v1", asset_class=sr.AssetClass.OPTIONS,
                categories=(sr.TradeCategory.OPTIONS,), timeframe="5m", status=sr.StrategyStatus.RESEARCH,
                entry_fn=None, metrics=None, source="main.py FNO_MOMO_B1798_GRID universe atm10_top5 (B-1798)",
                evidence=("01-Dec paper record (213 non-stale closes, 1.5 days): premium < Rs50 avg +17.8% (n=22), "
                          "Rs300+ -1.2% (n=162); NIFTY +11.8% avg vs BANKNIFTY -2.2%; 12:xx entries +15.6% avg vs "
                          "13-15h -2.5%; 62% of entries never rose 1%. Hypotheses only; no replay possible (no "
                          "intraday premium history)."),
                notes=("ACTIVE paper plan. Base " + sig + " (B-1780 grid) plus: " + kdesc + ". Exit: " + edesc +
                       ", sentiment flip, stale quote, 15:15 forced. Net of 0.8% cost. PAPER ONLY.")))
    return out


B1866_EXITS = (("trail3_hold20", "3% trail, 20-min hold"), ("trail5_hold45", "5% trail, 45-min hold"),
               ("trail5_hold60", "5% trail, 60-min hold"), ("trail8_hold60", "8% trail, 60-min hold"))
B1866_FILTERS = (("cmb_all", "all indices"), ("cmb_weekly", "NIFTY and SENSEX legs only"),
                 ("cmb_niftyonly", "NIFTY legs only"),
                 ("cmb_weekly_atrstop1p0", "NIFTY/SENSEX only, initial stop 1.0 x index 5-min ATR x delta (B-1836)"))


def _b1866_grid():
    """B-1866 (user 2026-12-04): combination grid on the best View 6 family, PAPER ONLY (parked marker _cmb_)."""
    out = []
    for sig in ("mom5m15m_idxdir_delta_ivatm_lev40", "mom5m15m_idxdir_delta_ivatm"):
        for f, fdesc in B1866_FILTERS:
            for ex, edesc in B1866_EXITS:
                out.append(sr.StrategyDef(
                    name=f"fno_atm10top5_momo__{sig}_{f}__long_opt__5m__{ex}__v1", asset_class=sr.AssetClass.OPTIONS,
                    categories=(sr.TradeCategory.OPTIONS,), timeframe="5m", status=sr.StrategyStatus.RESEARCH,
                    entry_fn=None, metrics=None, source="main.py FNO_MOMO_B1866_GRID universe atm10_top5 (B-1866)",
                    evidence=("View 6 paper 30-Nov..03-Dec, family n=219: trail5_hold30 +7.7%/trade, trail2_hold15 "
                              "+6.2%, 12% target +0.6% (cuts winners); NIFTY +12.0%, SENSEX +3.0%, BANKNIFTY -2.5%; "
                              "median peak +2.9%, p75 +9.5%. Hypotheses to paper-test, not tuned."),
                    notes=("ACTIVE paper plan. Base " + sig + " (atmchain_v1). Filter: " + fdesc + ". Exit: " + edesc +
                           ", sentiment flip, stale quote, 15:15 forced. Net of 0.8% cost. PAPER ONLY (parked).")))
    return out


B1891_EXITS = (("trail5_hold90", "5% trail, 90-min hold"), ("trail8_hold90", "8% trail, 90-min hold"),
               ("trail8_hold120", "8% trail, 120-min hold"), ("trail10_hold120", "10% trail, 120-min hold"))
B1891_FILTERS = (("c3_all", "all indices"), ("c3_niftyonly", "NIFTY legs only"),
                 ("c3_dte1", "legs <= 1 day to expiry"), ("c3_niftyonly_dte1", "NIFTY legs <= 1 day to expiry"))


def _b1891_grid():
    """B-1891 (user 2026-12-07): stage 3 grid on the best View 6 family, PAPER ONLY (parked marker _c3_)."""
    out = []
    for sig in ("mom5m15m_idxdir_delta_ivatm_lev40", "mom5m15m_idxdir_delta_ivatm"):
        for f, fdesc in B1891_FILTERS:
            for ex, edesc in B1891_EXITS:
                out.append(sr.StrategyDef(
                    name=f"fno_atm10top5_momo__{sig}_{f}__long_opt__5m__{ex}__v1", asset_class=sr.AssetClass.OPTIONS,
                    categories=(sr.TradeCategory.OPTIONS,), timeframe="5m", status=sr.StrategyStatus.RESEARCH,
                    entry_fn=None, metrics=None, source="main.py FNO_MOMO_B1891_GRID universe atm10_top5 (B-1891)",
                    evidence=("View 6 paper 30-Nov..07-Dec, family n=497: legs <= 1 day to expiry +4.6..+6.7%/trade vs "
                              "+0.2% (1.5-7 d), -0.4% (>= 7 d); trail5_hold60 +8.0%, trail8_hold60 +7.1%, "
                              "trail2_hold15 +1.4%. Time of day not tuned (flips by regime). Hypotheses, not tuned."),
                    notes=("ACTIVE paper plan. Base " + sig + " (atmchain_v1). Filter: " + fdesc + ". Exit: " + edesc +
                           ", sentiment flip, stale quote, 15:15 forced. Net of 0.8% cost. PAPER ONLY (parked).")))
    return out


def _b1867_news_grid():
    """B-1867 (user 2026-12-04): View 5 news-trade paper variants (main.NEWS_VARIANTS), PAPER ONLY, no real path."""
    out = []
    exits = [(st, tr, h) for st in (2, 5) for tr in (1.0, 1.5) for h in (2, 3)] + [(3, 0.5, 7)]
    fdesc = {"all": "same entry as the base news trade", "pub3": "3+ trusted publishers",
             "react": "stock reacting now (B-1551 test: day move, beats NIFTY, not fading, volume pace)"}
    for d in ("long", "short"):
        for f in ("all", "pub3", "react"):
            for st, tr, h in exits:
                if f == "all" and (st, tr, h) == (3, 0.5, 7):
                    continue
                out.append(sr.StrategyDef(
                    name=f"news_event__confirmed_{f}__{d}__1d__s{st}_t{tr:.1f}_h{h}d__v1".replace(".", "p"),
                    asset_class=sr.AssetClass.EQUITY_SWING if d == "long" else sr.AssetClass.EQUITY_INTRADAY,
                    categories=(sr.TradeCategory.SWING if d == "long" else sr.TradeCategory.SHORT_SELL,),
                    timeframe="1d", status=sr.StrategyStatus.RESEARCH, entry_fn=None, metrics=None,
                    source="main.py NEWS_VARIANTS / _news_variants_step, table news_paper_variants (B-1867)",
                    evidence=("Base news_event__confirmed__" + d + "__1d__v1 (3% stop, 0.5% trail, 7-day hold). "
                              "Exit/filter hypotheses to paper-test against the base on the same news, not tuned."),
                    notes=(f"ACTIVE paper plan. Filter: {fdesc[f]}. Exit: {st}% stop, trail {tr}% of entry behind the "
                           f"best price (B-1829 lock gap), max hold {h} days, plus sentiment weak / news reversed"
                           + (" / 14:50 IST intraday flatten" if d == "short" else "")
                           + ". One unit, no adds. Net of 0.8% cost. PAPER ONLY.")))
    return out


V3B = "fno_mostactive_momo__fast5m_idxconfirm_delta_ivrel_alldte__long_opt__5m__{ex}__v1"


def _b1835_b1836():
    """B-1835 weekly-only twins and B-1836 ATR initial-stop twins of View 6 roll 7 (fast_v3, PAPER)."""
    out = []
    for ex, edesc in (("trail2_hold15", "2% trail"), ("trail5_hold15", "5% trail")):
        out.append(sr.StrategyDef(
            name=V3B.format(ex=ex).replace("_alldte__long_opt__", "_alldte_weeklyonly__long_opt__"),
            asset_class=sr.AssetClass.OPTIONS, categories=(sr.TradeCategory.OPTIONS,), timeframe="5m",
            status=sr.StrategyStatus.RESEARCH, entry_fn=None, metrics=None,
            source="main.py FNO_MOMO_B1835_WEEKLY (underlyings NIFTY, SENSEX) (B-1835)",
            evidence=("View 6 roll 7 paper (n=20, to 02-Dec): monthly BANKNIFTY/FINNIFTY/MIDCPNIFTY (DTE 8+) n=14 "
                      "-Rs4,575 PF(INR) 0.47; weekly NIFTY/SENSEX n=6 +Rs4,144. Only NIFTY/SENSEX have weeklies "
                      "since Nov 2024. Hypothesis: paper twin."),
            notes=("ACTIVE paper plan. Same entry and exits as " + V3B.format(ex=ex) + " (" + edesc + ", 15-min "
                   "hold), legs of NIFTY and SENSEX only (skipped_variant_index). Net of 0.8% cost. PAPER ONLY.")))
    for k, s in ((1.0, "1p0"), (1.5, "1p5")):
        out.append(sr.StrategyDef(
            name=V3B.format(ex=f"trail2_hold15_atrstop{s}"), asset_class=sr.AssetClass.OPTIONS,
            categories=(sr.TradeCategory.OPTIONS,), timeframe="5m", status=sr.StrategyStatus.RESEARCH,
            entry_fn=None, metrics=None, source="main.py FNO_MOMO_B1836_ATRSTOP / _fno_atr_stop_price (B-1836)",
            evidence=("View 6 roll 7 paper: 11/20 trades never reached +0.5% and stopped at the -2% premium stop "
                      "(-Rs8,344); on monthlies 2% of premium is ~0.08% of the index, inside 5-min noise."),
            notes=(f"ACTIVE paper plan. Same entry as roll 7; initial stop = entry - {k} x index 5-min ATR x |delta| "
                   "(skipped_atr_stop_unavailable without index ATR or delta), then the 2% trail once it locks "
                   "break-even; 15-min hold. Net of 0.8% cost. PAPER ONLY.")))
    return out


B1926_EVIDENCE = ("B-1926 replay: 520 DISTINCT View 6 paper entries 30-Nov..07-Dec on their recorded premium paths, "
                  "observed-price fills, 2,127 exits x 17 filters; kept only PFnet > 1, n >= 20, profitable with the best "
                  "day removed. ")


def _b1926_grid():
    """B-1926 (user 2026-12-08): stage 4 PAPER grid in View 6 (parked marker _c4_) + View 5 solo-source news."""
    mom = ("fno_atm10top5_momo", ("mom5m15m_idxdir_delta_ivatm_lev40", "mom5m15m_idxdir_delta_ivatm"))
    cells = [(mom[0], sig, "c4_idxstrong", ex, "|index day move| >= 0.3% on the chosen leg's index, 20% target",
              "n=68, +1.7%/entry, PF 1.57, 4/5 days green") for sig in mom[1]
             for ex in ("trail2_tgt20_hold30", "trail3_tgt20_hold45")]
    for fam, sig in (("fno_atm10top5_momo", "mom5m15m_idxdir_delta_ivatm"),
                     ("fno_atmchain_momo", "atm10_mom5m15m_idxconfirm_delta_ivrel"),
                     ("fno_mostactive_momo", "fast5m_idxconfirm_delta_ivrel_alldte"),
                     ("fno_mostactive_momo", "top3_max_gain")):
        cells += [(fam, sig, "c4_niftypost", ex, "chosen leg is a NIFTY leg",
                   "any momentum family, NIFTY legs: n=115, +1.2%/entry, PF 1.33, 6/6 days green")
                  for ex in ("trail3_hold15", "trail5_hold45")]
    fsig = "fast5m_idxconfirm_delta_ivrel_alldte"
    cells += [("fno_mostactive_momo", fsig, "c4_chg15ge3", ex, "leg premium up >= 3% over 15 min",
               "n=40, +1.1%/entry, PF 1.66, 4/5 days green") for ex in ("trail2_hold15", "trail3_hold15")]
    cells.append(("fno_mostactive_momo", fsig, "c4_oibuild", "trail2_hold15", "OI long build-up or short covering",
                  "n=71, +0.6%/entry, PF 1.38"))
    out = []
    for fam, sig, f, ex, fdesc, ev in cells:
        out.append(sr.StrategyDef(
            name=f"{fam}__{sig}_{f}__long_opt__5m__{ex}__v1", asset_class=sr.AssetClass.OPTIONS,
            categories=(sr.TradeCategory.OPTIONS,), timeframe="5m", status=sr.StrategyStatus.RESEARCH,
            entry_fn=None, metrics=None, source="main.py FNO_MOMO_B1926_GRID (B-1926)", evidence=B1926_EVIDENCE + ev,
            notes=("ACTIVE paper plan. Base " + sig + ". Filter on the chosen candidate: " + fdesc + ". Exit: " + ex +
                   ", sentiment flip, stale quote, 15:15 forced. Net of 0.8% cost. PAPER ONLY (parked _c4_).")))
    for d in ("long", "short"):
        for st, tr, h in ((2, 1.0, 2), (5, 1.5, 3), (3, 0.5, 7)):
            out.append(sr.StrategyDef(
                name=f"news_event__confident_solo__{d}__1d__s{st}_t{tr:.1f}_h{h}d__v1".replace(".", "p"),
                asset_class=sr.AssetClass.EQUITY_SWING if d == "long" else sr.AssetClass.EQUITY_INTRADAY,
                categories=(sr.TradeCategory.SWING if d == "long" else sr.TradeCategory.SHORT_SELL,),
                timeframe="1d", status=sr.StrategyStatus.RESEARCH, entry_fn=None, metrics=None,
                source="main.py NEWS_VARIANTS filter solo / _news_variants_step (B-1926)",
                evidence=("No confirmed (2-publisher) news fired 03..08-Dec, so the B-1867 grid has no rows. "
                          "Hypothesis: one trusted publisher's hard event + a confident score. Paper evidence only."),
                notes=(f"ACTIVE paper plan. Gate: confident score + 1 trusted publisher hard event. Exit: {st}% stop, "
                       f"trail {tr}%, max hold {h} days, sentiment weak / news reversed"
                       + (" / 14:50 IST flatten" if d == "short" else "") + ". Net of 0.8% cost. PAPER ONLY.")))
    return out


B2052_EVIDENCE = ("B-2052: 4,392 View 6 paper trades 23-Nov..17-Dec bucketed by the Greeks at entry: |delta| 0.20-0.35 "
                  "PF 1.63, 0.35-0.50 PF 1.24, 0.50-0.65 PF 0.39; dte 1-2 PF 1.42, 4-8 PF 1.27, expiry day 0.53, >= 8 "
                  "0.41; gamma >= 0.004 PF 0.05; OI build-up PF 1.11-1.15 vs unwinding/covering/flat 0.10-0.45; "
                  "long_buildup CE PF 4.16 vs short_covering CE 0.40. One 18-day window, correlated tags: hypotheses. ")


def _b2052_grid():
    """B-2052 Greeks grid (_c5_) and B-2053 options-led direction (_c6_): View 6 PAPER ONLY (user 2026-12-18).
    Tags mirror main.FNO_MOMO_B2052_GRID / FNO_MOMO_B2053_GRID (no main import: main imports the registry)."""
    exits = (("trail3arm1r_hold15", 15), ("trail3arm1r_hold30", 30))
    cells = []
    for dc, dl in (("d20_35", "0.20-0.35"), ("d35_50", "0.35-0.50")):
        for tc, tl in (("dte1_2", "1-2"), ("dte4_8", "4-8")):
            for oc, ol in (("oiany", ""), ("oibuild", ", OI long/short build-up")):
                for ic, il in (("ivany", ""), ("ivleatm", ", IV <= same-type ATM IV")):
                    for ec, hm in exits:
                        cells.append((f"fno_atm10top5_greeks__c5_{dc}_{tc}_{oc}_{ic}__long_opt__5m__{ec}__v1",
                                      f"|delta| {dl}, dte {tl}{ol}{il}. Direction: index day move; premium rising "
                                      "over 5 and 15 min", hm, "FNO_MOMO_B2052_GRID (B-2052)",
                                      "Greek filters on the index-direction momentum leg."))
    for mode in ("oi15", "pcr15", "pcr30", "skew15", "vote2"):
        for ec, hm in exits:
            cells.append((f"fno_atm10top5_optlead__c6_{mode}__long_opt__5m__{ec}__v1",
                          f"|delta| 0.35-0.50, dte 1-8. Direction from the option chain: {mode}", hm,
                          "FNO_MOMO_B2053_GRID (B-2053)", f"Direction from the option chain ({mode}); thresholds untested."))
    return [sr.StrategyDef(
        name=n, asset_class=sr.AssetClass.OPTIONS, categories=(sr.TradeCategory.OPTIONS,), timeframe="5m",
        status=sr.StrategyStatus.RESEARCH, entry_fn=None, metrics=None, source="main.py " + src,
        evidence=B2052_EVIDENCE + ev,
        notes=("ACTIVE paper plan. NIFTY/SENSEX ATM +-10 (+ top-5) legs, never expiry day, gamma < 0.004, " + d
               + f". Exit: 3% stop, trail arms at +1R, time exit {hm} min, stale quote, 15:15 forced. Net of 0.8% cost. "
               "PAPER ONLY (parked).")) for n, d, hm, src, ev in cells]
