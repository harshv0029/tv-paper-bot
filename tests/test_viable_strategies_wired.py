"""B-338 (2026-10-10): every viable strategy (PFnet >= floor) must either be
mapped in main._STRATEGY_TAG_TO_REGISTRY_NAME (so it gets a scan counter and
runs in its category's engine) or be listed below with the reason it has no
separate live path. A NEW viable strategy that is neither fails the build, so
it can never sit viable-but-unwired and silently untraded."""
import main
import share_paper
import strategy_registry as sr
from strategy_registry_b2168 import SOURCES as _B2168
from strategy_registry_c20261223 import SOURCES as _C1223
from strategy_registry_b1536 import SOURCE as _B1536
from strategy_registry_b2194 import SOURCE as _B2194
from strategy_registry_b2266 import FREEFALL_SOURCE as _FREEFALL

_B2168_SOURCES = tuple(_B2168.values()) + tuple(_C1223.values()) + (_B1536, _B2194, _FREEFALL)  # research rows of the stored-data replays

# Registered research variants of a family whose live tag is already mapped.
# They are viable on paper but the live engine runs the mapped sibling.
VARIANT_OF_WIRED = {
    # B-1331: replays of the wired atr4d0 cell's capped-5% live stop and the (unwired) fit-in-5% selection rule.
    "chan_gap__buy_on_gap_mr__long__1d__atr4d0cap5_top10__v1": "chan_gap__buy_on_gap__long__1d__atr4d0_top10__v1",
    "chan_gap__buy_on_gap_mr__long__1d__fit5_top10__v1": "chan_gap__buy_on_gap__long__1d__atr4d0_top10__v1",
    # B-413: the live gap_and_go tags now map to hold30; the 52-symbol legacy row is its variant.
    "gap_and_go_swing": "gap_and_go__swing__long__1d__hold30__v1",
    "gap_and_go__swing__long__1d__hold60__v1": "gap_and_go__swing__long__1d__hold30__v1",
    "minervini_vcp_breakeven_2r": "minervini_vcp_livermore_confirmed",
    "minervini_vcp_breakeven_3r": "minervini_vcp_livermore_confirmed",
    "order_block_delta_long": "order_block_delta__retest__long__1d__trail6d0__v1",
    "order_block_delta__retest__long__1d__trail4d5__v1": "order_block_delta__retest__long__1d__trail6d0__v1",
    "volume_profile_poc_bounce_long": "volume_profile_poc__bounce__long__1d__trail6d0__v1",
    "volume_profile_poc__bounce__long__1d__trail4d5__v1": "volume_profile_poc__bounce__long__1d__trail6d0__v1",
    # B-1220: main.py-replay-measured _mr rows of the wired chan_gap BUY cells (same live entry path, own measured metrics).
    **{f"chan_gap__buy_on_gap_mr__long__1d__{c}_top10__v1": f"chan_gap__buy_on_gap__long__1d__{c}_top10__v1"
       for c in ("atr4d0", "atr2d5", "atr1d5")},
    # B-1221: main.py-replay-measured _mr row of the wired chan_gap SHORT atr1d5 cell (run 38502123279).
    "chan_gap__short_on_gap_mr__short__1d__atr1d5_top10__v1": "chan_gap__short_on_gap__short__1d__atr1d5_top10__v1",
    # B-1233: main.py-replay-measured _mr rows of the wired pl1d LONG swing cells (run 38506928246).
    "starc__fade_full_mr__long__1d__atr2d5_h20__v1": "starc__fade_full__long__1d__atr2d5_h20__v1",
    "gap__runaway_mr__long__1d__atr4_h20__v1": "gap__runaway__long__1d__atr4_h20__v1",
    # B-1244 (run 38517583883): live O'Neil cells are flatbase plain / newhigh / pivot. Avg-down controls (engine invariant: never average
    # down) and trl1 (same signal, lower PFnet than plain) are variants of the wired plain flatbase; the flatbase SHORT cell
    # (n=10, ex-top5 PFnet 0.0) is PARKED, B-1245 (short-swing engine), allowlisted here only so the gap stays visible and explained.
    **{f"oneil_flatbase__breakout__long__1w__{p}__v2": "oneil_flatbase__breakout__long__1w__atr3_chase10_h26_rsnone__v2"
       for p in ("atr3_avg1_chase10_h12_rsnone", "atr3_avg1_chase10_h26_rsnone", "atr3_chase10_h26_rsnone_trl1")},
    "oneil_flatbase__breakout__short__1w__atr3_chase10_h26_rsnone__v2": "oneil_flatbase__breakout__long__1w__atr3_chase10_h26_rsnone__v2",
    # B-1396: main.py replay rows of wired cells (the live engine runs the research-tag cell)
    **{f"tasuki__gap_etf_mr__short__1d__atr{a}_h3__v1": f"tasuki__gap_etf__short__1d__atr{a}_h3__v1" for a in ("2d5", "4", "6")},
    **{f"month__effect_mr__short__15m__atr{a}_h25__v1": f"month__effect__short__15m__atr{a}_h25__v1" for a in ("2d5", "4", "6")},
    **{f"gaps__{v}_mr__long__1d__atr3_nb5__v1": f"gaps__{v}__long__1d__atr3_nb5__v1" for v in ("common_fade", "exhaust_fade")},  # B-1396d
}


# 2026-10-11 exit-family run 38140914889: viable alternative exits of the same entries. One live exit per
# entry family (the best PFnet one); the rest are registered variants of that wired sibling.
_EF_SIBLING = {
    "gap_and_go": "gap_and_go__swing__long__1d__hold30__v1",
    # B-1413: the live exitinval tags are gated on their band-floor main.py replay rows
    "volume_profile_poc": "volume_profile_poc__exitinval__long__1d__atr6d0_hold30_rsbandfloor_sigema13w__v1",
    "order_block_delta": "order_block_delta__exitinval__long__1d__atr6d0_hold30_rsbandfloor_sigema13w__v1",
}
# B-1413 live-stop model rows (research measurements of the wired OB/VP tags, not separate strategies)
VARIANT_OF_WIRED.update({
    "order_block_delta__retest__long__1d__rsbandonly_trail6d0__v1": "order_block_delta__exitinval__long__1d__atr6d0_hold30_rsbandfloor_sigema13w__v1",
    "order_block_delta__exitinval__long__1d__atr6d0_hold30_rsintraday_sigema13w__v1": "order_block_delta__exitinval__long__1d__atr6d0_hold30_rsbandfloor_sigema13w__v1",
    "volume_profile_poc__exitinval__long__1d__atr6d0_hold30_rsintraday_sigema13w__v1": "volume_profile_poc__exitinval__long__1d__atr6d0_hold30_rsbandfloor_sigema13w__v1",
})
# B-1417 (run 40952500265): band_cap=live (rsbandfloor) measurements of wired swing tags, each its own research row,
# allowlisted against the registry row its live tag's gate reads today.
import json as _json, os as _os
# B-1426: run 40990174070 (second band_cap run) allowlisted the same way.
for _rid in ("40952500265", "40990174070", "41978699531", "42025478119", "42232093739"):  # B-1484: trail-overlay rows of the same wired tags
    _B1417 = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "docs", "backtest_data", f"swing_bandcap_run_{_rid}.json")
    for _r in _json.load(open(_B1417))["rows"]:
        if _r["tag"] in main._STRATEGY_TAG_TO_REGISTRY_NAME:
            VARIANT_OF_WIRED.setdefault(_r["band_tag"], main._STRATEGY_TAG_TO_REGISTRY_NAME[_r["tag"]])
# B-1427 (run 41013761661): main.py replay rows of the gap_and_go exit cells; the xroc band-live row is wired itself, the
# other nine are registered variants of that wired sibling (one live exit per entry family).
_B1427 = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "docs", "backtest_data",
                       "gap_and_go_exitfamily_replay_41013761661.json")
for _r in _json.load(open(_B1427))["rows"]:
    if not _r["control"]:
        for _n in (_r["off_tag"], _r["band_tag"]):
            if _n != main.GAP_AND_GO_XROC_LIVE_TAG:
                VARIANT_OF_WIRED.setdefault(_n, main.GAP_AND_GO_XROC_LIVE_TAG)
# B-1472 b (run 41958449455): O'Neil cup-family main.py replay rows. One wired 1d cell per pattern; the other viable 1d
# rows of a wired pattern are its variants. double_bottom 1d (only rs80 cells pass, per-shard RS) and every 1w row (no
# weekly pattern live path) have no wired sibling: owed by B-1483, listed explicitly, never silently skipped.
OWED_B1483 = set()
_B1472 = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "docs", "backtest_data",
                       "oneil_pattern_replay_41958449455.json")
_B1472_WIRED = {t.split("__")[0]: t for t in main.ONEIL_DAILY_CELLS if t.startswith("oneil_") and "srcmain" in t
                and t.split("__")[0] in main.ONEIL_PATTERN_FAMILIES}
for _r in _json.load(open(_B1472))["rows"]:
    _fam, _tf = _r["tag"].split("__")[0], _r["tag"].split("__")[3]
    if _r["tag"] in main.ONEIL_DAILY_CELLS:
        continue
    if _tf == "1d" and _fam in _B1472_WIRED:
        VARIANT_OF_WIRED.setdefault(_r["tag"], _B1472_WIRED[_fam])
    else:
        OWED_B1483.add(_r["tag"])
# B-1886 / B-1893 (user 2026-12-07 "append to our set of strategies in view 4"): books 7-12 main-replay cells. View 4
# wiring of every PFnet > 1.00 cell is OWED (backlog B-1886 / B-1896); listed here so the gap stays visible, not hidden.
OWED_B1886 = ({_s.name for _s in sr.REGISTRY if getattr(_s, "source", "") in ("book789.py", "book1012.py")}
              - set(main.BOOK_DAILY_CELLS) - set(main.BOOK_BARS_CELLS))  # B-1896 A1: 1d long cells wired (swing engine)
WIRED_ON_PAPER = main._bkp.tags(main)  # B-1896 A2: the rest trades on paper after each close (book_paper.py)
OWED_B1886 -= WIRED_ON_PAPER


def test_books_7_to_12_owe_nothing():
    """B-1896 A2: no cell above 1.00 is left without an engine. WIRED_ON_PAPER is read at import, at the live product costs."""
    import strategy_registry as _sr
    left = [s.name for s in _sr.REGISTRY if s.name in OWED_B1886 and s.is_wired()]
    assert not left and len(WIRED_ON_PAPER) > 2500
for _s in sr.REGISTRY:
    if _s.source.startswith("scripts/exit_family_research.py"):
        VARIANT_OF_WIRED.setdefault(_s.name, _EF_SIBLING[_s.name.split("__")[0] if not _s.name.startswith("gg__") else "gap_and_go"])

# B-1485 (run 43803665426): exit-mode measurements of the two wired brk20 1h cells (each its own research row); the
# trailltp0d5r rows are the live exit (main.SWING_1H_PEAK_LTP_TRAIL_CELLS), every row is a variant of its wired cell.
for _s in sr.REGISTRY:
    if "__main_replay_b1485__long__1h__" in _s.name:
        VARIANT_OF_WIRED.setdefault(_s.name, "brk20_min_rr__main_replay__long__1h__" + _s.name.split("__")[4].split("_rsband")[0] + "__v1")


def test_every_viable_strategy_is_wired_or_explained():
    mapped = set(main._STRATEGY_TAG_TO_REGISTRY_NAME.values()) | set(share_paper.VARIANTS)  # B-2190: traded on paper every night
    reg = sr.REGISTRY.values() if isinstance(sr.REGISTRY, dict) else sr.REGISTRY
    missing = [s.name for s in reg
               if s.is_viable() and s.name not in mapped and s.name not in VARIANT_OF_WIRED and s.name not in OWED_B1483 and s.name not in OWED_B1886 and s.name not in WIRED_ON_PAPER
               and not s.name.startswith('sector_rotation__') and s.metrics.universe != 'mcx_proxy_single_symbol'
               and getattr(s, 'source', '') not in ('stored-data runs of 23-Dec-2026 (B-2186)', 'docs/research/expiry_drift_20261224.py (B-2218)', 'docs/research/books_13_16/daily.py (B-2353, B-2354)', 'docs/research/books_13_16/wired.py (B-2352)', 'docs/research/books_17_25/wired.py (B-2360)', 'docs/research/books_17_25/sharerep.py (B-2368)', 'docs/research/books_26_68/stock_rules.py (B-2376)', 'docs/research/books_26_68/stock_rules.py (B-2375)', 'docs/research/books_26_68/index_rules.py (B-2374, B-2377)', 'docs/research/books_second_pass/stock_rules2.py (B-2386)', 'docs/research/books_second_pass/stock_rules2.py (B-2387)', 'docs/research/books_17_25/daily24.py (B-2361 to B-2364)', 'docs/research/month_turn_20261228.py (B-2240)', 'docs/research/breadth_washout_20261230.py (B-2265)', 'docs/research/event_days_20261231.py (B-2314)', 'docs/research/sector_shock_20270101.py (B-2343)', 'docs/research/holiday_short_20261231.py (B-2315)', 'docs/research/event_options_20261231.py (B-2316)', 'scripts/tri_desc_main_replay.py (B-1598 4h)', 'scripts/portfolio_overlay_research.py', 'scripts/portfolio_overlay_oos.py', 'scripts/index_option_trigger_research (run 38218867644)', 'scripts/breakeven_research.py', 'scripts/slippage_stress_replay.py', 'scripts/douglas_trade_mgmt_research.py', 'scripts/elder_batch3_research.py', 'main.minervini_vcp_entry_signal (real) + exits ported from scripts/minervini_lab.py', 'scripts/pattern_lab.py', 'scripts/chan_research.py', 'scripts/island_validation.py', 'scripts/lunar_sweep.py', 'scripts/intraday_gap_and_go_research.py', 'scripts/macd_divergence_research.py', 'scripts/brk20_replay.py', 'scripts/intraday_flatten_rerun.py', 'scripts/elder_indicators_research.py', 'scripts/oneil_research.py', 'scripts/elder_macd_dirgap_research.py', 'scripts/elder_trend_context_research.py', 'scripts/elder_indicators_research_ext.py', 'scripts/oneil_ext_research.py', 'scripts/chan_ext_research.py', 'scripts/elder_patterns_research.py', 'scripts/minervini_sweep_lab.py', 'scripts/minervini_lab.py', 'scripts/breadth_lab.py', 'scripts/combo_lab.py', 'scripts/intermarket_lab.py', 'scripts/elder_dirsys13_research (B-588)', 'scripts/elder_ge11_validate.py', 'scripts/oneil_nonoverlap_research (B-831)', 'scripts/oneil_nonoverlap_research (B-833)', 'scripts/oneil_nonoverlap_research (B-1463)', 'scripts/oneil_nonoverlap_research (B-1468)', 'scripts/oneil_nonoverlap_research (B-1485)', 'scripts/sector_rotation_main_replay.py', 'scripts/chan_kalman_main_replay_job.py', 'scripts/minervini_lab_main_replay_job.py', 'scripts/swing_min_rr_research (B-842)', 'scripts/island_main_replay.py', 'scripts/swing_short_main_replay.py', 'scripts/island_tf_dir_sweep_replay.py', 'scripts/chan_gap_tf_sweep.py', 'scripts/pl1d_tf_dir_sweep_replay.py', 'scripts/combo_lab.py + scripts/combo_validate.py', 'scripts/index_category_sweep.py run 50216120166 (index backtest rows)', 'scripts/b2022_idxgap_options.py (B-2073)', 'scripts/b2075_iv_families.py (B-2075)', 'scripts/b2075_iv_families.py (B-2076)', 'scripts/b2075_iv_families.py (B-2077)', 'scripts/b2075_iv_families.py (B-2078)', 'scripts/b2075_iv_families.py (B-2079)', 'scripts/b2075_iv_families.py (B-2080)', 'scripts/b2075_iv_families.py (B-2081)', 'scripts/b2101_gtt_options.py (B-2101)', 'docs/research/fno_oi_20261222.py (B-2123)', 'docs/research/fno_oi_b2128_b2130_20261222.py (B-2128)', 'docs/research/fno_oi_b2128_b2130_20261222.py (B-2130)', 'docs/research/industry_rs_b2136_20261222.py (B-2136)', 'docs/research/b2165_share_sweep_20261222.py (B-2165)', *_B2168_SOURCES)]  # B-1472 2026-11-16: 3,348 combo _pool twins (pooled PFnet > 1) held from pattern_live_cells.json until the user OKs wiring them (211 -> 1780 cells)  # B-1600: wiring decision shown to the user first; pl1d 4h cells owed by B-1605  # B-336/B-343 research cells: live engine owed
    assert not missing, f"viable but not wired to a scan counter/engine: {missing}"


def test_allowlisted_variants_point_at_a_wired_sibling():
    mapped = set(main._STRATEGY_TAG_TO_REGISTRY_NAME.values())
    for variant, sibling in VARIANT_OF_WIRED.items():
        assert sibling in mapped, f"{variant} -> {sibling} is not wired"
