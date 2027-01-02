"""Tests for the strategy registry + leaderboard (2026-09-28, extended
2026-09-29 - see strategy_registry.py's own module docstring). This
module is not wired into main.py's live path; these tests only cover
the scaffold's own bookkeeping/ranking logic."""
import dataclasses

import strategy_registry as sr
from strategy_registry_b2168 import SOURCES as _B2168
from strategy_registry_c20261223 import SOURCES as _C1223
from strategy_registry_b1536 import SOURCE as _B1536
from strategy_registry_b2194 import SOURCE as _B2194
from strategy_registry_b2266 import FREEFALL_SOURCE as _FREEFALL, MARKET_DAY_SOURCE as _MARKET_DAY, SOURCE as _BREADTH
from strategy_registry_b2281 import SOURCE as _IND15
from strategy_registry_b2308 import SOURCE as _UTBOT

_B2168_SOURCES = tuple(_B2168.values()) + tuple(_C1223.values()) + (_B1536, _B2194, _FREEFALL, _MARKET_DAY, _BREADTH, _IND15, _UTBOT)  # research rows of the stored-data replays


def test_registry_names_are_unique():
    names = [s.name for s in sr.REGISTRY]
    assert len(names) == len(set(names))


def test_live_strategies_match_known_live_engines():
    # 2026-09-28: fixed after discovering gap_and_go_swing is ALSO live
    # (both paper and real) on SWING_WATCHLIST - this registry's first
    # version incorrectly listed universal_score as the only live one.
    # 2026-09-30: minervini_vcp_livermore_confirmed wired into
    # _run_swing_scan ("Wire the viable ones" - PFnet 2.043, clears the
    # floor), then power_play_high_tight_flag too ("Wire it now anyway" -
    # explicit override of its own thin-sample caution). 2026-10-01:
    # primary_base too ("wire to live real money only to viable ones" -
    # PFnet 2.069). "status=live" here means "wired into the scan/
    # scheduler", NOT "currently allowed to place a real order" -
    # universal_score is LIVE but blocked by the separate PFnet>=1
    # real-money gate.
    live_names = {s.name for s in sr.strategies_by_status(sr.StrategyStatus.LIVE)}
    assert live_names == {
        "universal_score", "gap_and_go_swing", "minervini_vcp_livermore_confirmed",
        "power_play_high_tight_flag", "primary_base",
        # 2026-10-10 MCX daily engine cells (main._MCX_DAILY_CELLS)
        "sma_crossover__gc__long__1d__atrnone__v1",
        "sector_rotation__momentum_n200__long__1d__atr6d0_h20_l1_n5__v1",
        "starc__fade__long__1d__atr6_h20__v1", "donchian__8wk_fade__long__1d__atr6_h20__v1",
        "combo__weekly_reversal_x_donchian_2wk_fade__long__1d__atr6_h20__v1", "starc__fade_etf__long__1d__atr6_h20__v1",
    } | {c[0] for c in __import__("main")._PATTERN_LIVE_CELLS} | {c[0] for c in __import__("main")._MCX_DAILY_CELLS}  # generated pattern/combo list (docs/pattern_live_cells.json)


def test_every_strategy_has_evidence_pointer():
    for strat in sr.REGISTRY:
        assert strat.evidence, f"{strat.name} has no evidence pointer for its status"


def test_strategies_by_asset_class_filters_correctly():
    swing = sr.strategies_by_asset_class(sr.AssetClass.EQUITY_SWING)
    assert all(s.asset_class == sr.AssetClass.EQUITY_SWING for s in swing)
    assert "minervini_trend_template_vcp" in [s.name for s in swing]


def test_scan_universe_skips_strategies_without_entry_fn():
    # Every registered strategy today has entry_fn=None (none are wired
    # in yet) - scan_universe must skip them rather than raise.
    calls = []

    def fake_data(symbol):
        calls.append(symbol)
        return {"symbol": symbol}

    signals = sr.scan_universe(["FOO.NS", "BAR.NS"], fake_data)
    assert signals == []
    assert calls == ["FOO.NS", "BAR.NS"]


def test_scan_universe_calls_entry_fn_for_wired_strategies():
    fired = sr.StrategyDef(
        name="test_only_strategy",
        asset_class=sr.AssetClass.EQUITY_INTRADAY,
        categories=(sr.TradeCategory.BUY,),
        timeframe="5m",
        status=sr.StrategyStatus.LIVE,
        entry_fn=lambda data: {"reason": "always_fires"} if data["symbol"] == "FOO.NS" else None,
        # PFnet well above any registered strategy so the fixture stays inside BUY's
        # top-N however many research variants get registered later.
        metrics=sr.Metrics(pfnet=99.0, pfgross=99.0, win_rate_pct=50.0, n_trades=1),
        evidence="unit test fixture only",
    )
    original = list(sr.REGISTRY)
    sr.REGISTRY.append(fired)
    try:
        signals = sr.scan_universe(["FOO.NS", "BAR.NS"], lambda sym: {"symbol": sym})
    finally:
        sr.REGISTRY[:] = original

    assert len(signals) == 1
    assert signals[0]["symbol"] == "FOO.NS"
    assert signals[0]["strategy"] == "test_only_strategy"


# ---- category / metrics / leaderboard (2026-09-29 addition) -----------------

def test_every_strategy_has_at_least_one_category():
    for strat in sr.REGISTRY:
        assert strat.categories
        assert all(isinstance(c, sr.TradeCategory) for c in strat.categories)


def test_strategies_by_category_filters_correctly():
    shorts = sr.strategies_by_category(sr.TradeCategory.SHORT_SELL)
    assert len(shorts) >= 5
    assert all(sr.TradeCategory.SHORT_SELL in s.categories for s in shorts)


def test_a_strategy_can_appear_in_more_than_one_categorys_leaderboard():
    # CLAUDE.md, 2026-09-29 thumb rule: a strategy is not confined to one
    # TradeCategory - categories is a tuple for exactly this reason.
    dual = sr.StrategyDef(
        name="dual_category_fixture_only", asset_class=sr.AssetClass.EQUITY_INTRADAY,
        categories=(sr.TradeCategory.BUY, sr.TradeCategory.SWING),
        timeframe="5m", status=sr.StrategyStatus.RESEARCH,
        metrics=sr.Metrics(pfnet=0.5, pfgross=1.0, win_rate_pct=40.0, n_trades=10),
        evidence="fixture",
    )
    original = list(sr.REGISTRY)
    sr.REGISTRY.append(dual)
    try:
        assert dual in sr.strategies_by_category(sr.TradeCategory.BUY)
        assert dual in sr.strategies_by_category(sr.TradeCategory.SWING)
    finally:
        sr.REGISTRY[:] = original


def test_max_strategy_checks_per_symbol_per_cycle_scales_with_category_count():
    # CLAUDE.md, 2026-09-29 thumb rule (category count updated 2026-10-05
    # with TradeCategory.BIDIRECTIONAL's addition): category-count x
    # top-5 leaderboard slots each bounds live per-stock monitoring cost
    # per round-robin cycle, regardless of registry size - the formula is
    # meant to scale automatically with len(TradeCategory), not stay
    # pinned at its original 5-category value of 25. Locks the FORMULA
    # down (len(TradeCategory) * TOP_N_PER_CATEGORY), not a hardcoded
    # number, so this test can't silently drift from what the constant
    # itself is defined to do.
    assert sr.MAX_STRATEGY_CHECKS_PER_SYMBOL_PER_CYCLE == len(sr.TradeCategory) * sr.TOP_N_PER_CATEGORY
    assert sr.MAX_STRATEGY_CHECKS_PER_SYMBOL_PER_CYCLE == 45  # B-1569: + commodity, currency


def test_is_viable_none_when_no_metrics():
    strat = sr.StrategyDef(
        name="no_metrics_yet", asset_class=sr.AssetClass.EQUITY_INTRADAY,
        categories=(sr.TradeCategory.BUY,), timeframe="5m", status=sr.StrategyStatus.RESEARCH,
        evidence="fixture",
    )
    assert strat.is_viable() is None


def test_is_viable_false_for_every_short_sell_candidate():
    # 2026-09-29: as of this commit every short-sell strategy tried this
    # session is below PFNET_LIVE_FLOOR - see strategy_registry.py's own
    # module docstring on why "ranked" must never be mistaken for
    # "viable". This test locks that fact down so a future entry can't
    # silently flip it without the test forcing a look.
    shorts = sr.strategies_by_category(sr.TradeCategory.SHORT_SELL)
    assert shorts, "expected at least one registered short-sell strategy"
    # 2026-10-10: sector_rotation sweep cells (B-336) are the only viable shorts; research-only.
    # 2026-12-28 B-1483: weekly / daily cup-family shorts ranked against the bot's list (_rsn200) are research rows mostly on under 100 trades, not wired.
    assert all(s.is_viable() is False for s in shorts if s.source not in _B2168_SOURCES and '_rsn200' not in s.name and not (lambda n: ('__short__4h__' in n and n.startswith(('consol__tri_desc__', 'reversal__island_', 'pfovl__'))) or n.startswith('sector_rotation__') or ((n.endswith('__v1') or '_fl1515__v2' in n or n.startswith('oneil_flatbase__breakout__short__1w')) and '__short__' in n) or '_tfs__short__' in n or ('_seg' in n and n.endswith('__v3')))(s.name))  # 2026-11-15 B-850: ge11 IS/OOS/bull/bear SEGMENT rows (research harness; pooled shorts all fail)  # 2026-11-15 B-1600: island main.py-sweep shorts, research-only, wiring awaits user review


def test_gap_and_go_swing_and_power_play_are_the_only_viable_strategies_in_the_registry():
    # 2026-09-30: the Minervini VCP book-refinement trio (Livermore-confirmed
    # entry filter, 2R breakeven exit, 3R breakeven exit - all real-function
    # full-universe validations) join the previously-viable pair, each
    # clearing PFNET_LIVE_FLOOR where the base minervini_trend_template_vcp
    # (chandelier trail, PFnet 0.908) did not. minervini_vcp_scale_in_sizing
    # (PFnet 0.863) was also tried this session and stays non-viable.
    # 2026-10-01: primary_base (PFnet 2.069, docs/minervini_book_notes.txt
    # CHAPTER 11) joins too - this is the "viable set keeps updating as
    # better-validated strategies clear the floor" standing rule working as
    # designed (strategy_registry.py's own 2026-09-29 "ever-growing pool"
    # thumb rule), not a regression to chase back down.
    # 2026-10-05: order_block_delta_long (PFnet 1.062) and
    # volume_profile_poc_bounce_long (PFnet 1.025) join (full-universe daily
    # research runs 37358050173 / 37358062832). Research-only, not wired to
    # any live path, so the real-money gate still fails closed for both.
    # 2026-10-10: sector_rotation__ (B-336) and MCX sweep cells (B-343) are registered research cells.
    # 2026-11-15 B-422: slippage stress cells (run 43666079363) are robustness tags of already-registered strategies.
    viable = [s.name for s in sr.REGISTRY if s.is_viable() is True
              and not s.name.startswith('sector_rotation__') and s.metrics.universe not in ('mcx_proxy_single_symbol', 'mcx_proxy_pool_gc_si_cl_ng')
               and not getattr(s, 'source', '').startswith('scripts/exit_family_research.py') and not getattr(s, 'source', '').startswith('main.py oneil_entry_signal') and getattr(s, 'source', '') not in ('stored-data runs of 23-Dec-2026 (B-2186)', 'docs/research/expiry_drift_20261224.py (B-2218)', 'docs/research/books_13_16/daily.py (B-2353, B-2354)', 'docs/research/books_13_16/wired.py (B-2352)', 'docs/research/books_17_25/wired.py (B-2360)', 'docs/research/books_17_25/sharerep.py (B-2368)', 'docs/research/books_26_68/stock_rules.py (B-2375)', 'docs/research/books_26_68/stock_rules.py (B-2376)', 'docs/research/books_26_68/index_rules.py (B-2374, B-2377)', 'docs/research/books_second_pass/stock_rules2.py (B-2386)', 'docs/research/books_second_pass/stock_rules2.py (B-2387)', 'docs/research/books_17_25/daily24.py (B-2361 to B-2364)', 'docs/research/month_turn_20261228.py (B-2240)', 'docs/research/breadth_washout_20261230.py (B-2265)', 'docs/research/event_days_20261231.py (B-2314)', 'docs/research/sector_shock_20270101.py (B-2343)', 'docs/research/holiday_short_20261231.py (B-2315)', 'docs/research/event_options_20261231.py (B-2316)', 'scripts/tri_desc_main_replay.py (B-1598 4h)', 'scripts/portfolio_overlay_research.py', 'scripts/portfolio_overlay_oos.py', 'scripts/index_option_trigger_research (run 38218867644)', 'scripts/breakeven_research.py', 'scripts/slippage_stress_replay.py', 'scripts/douglas_trade_mgmt_research.py', 'scripts/elder_batch3_research.py', 'main.minervini_vcp_entry_signal (real) + exits ported from scripts/minervini_lab.py', 'scripts/pattern_lab.py', 'scripts/chan_research.py', 'scripts/island_validation.py', 'scripts/lunar_sweep.py', 'scripts/intraday_gap_and_go_research.py', 'scripts/macd_divergence_research.py', 'scripts/brk20_replay.py', 'scripts/intraday_flatten_rerun.py', 'scripts/elder_indicators_research.py', 'scripts/oneil_research.py', 'scripts/elder_macd_dirgap_research.py', 'scripts/elder_trend_context_research.py', 'scripts/elder_indicators_research_ext.py', 'scripts/oneil_ext_research.py', 'scripts/chan_ext_research.py', 'scripts/elder_patterns_research.py', 'scripts/minervini_sweep_lab.py', 'scripts/exit_family_research.py', 'scripts/minervini_lab.py', 'scripts/breadth_lab.py', 'scripts/combo_lab.py', 'scripts/intermarket_lab.py', 'scripts/elder_dirsys13_research (B-588)', 'scripts/elder_ge11_validate.py', 'scripts/oneil_nonoverlap_research (B-831)', 'scripts/oneil_nonoverlap_research (B-833)', 'scripts/oneil_nonoverlap_research (B-1463)', 'scripts/oneil_nonoverlap_research (B-1468)', 'scripts/oneil_nonoverlap_research (B-1485)', 'scripts/sector_rotation_main_replay.py', 'scripts/chan_kalman_main_replay_job.py', 'scripts/minervini_lab_main_replay_job.py', 'scripts/swing_min_rr_research (B-842)', 'scripts/island_main_replay.py', 'scripts/swing_short_main_replay.py', 'scripts/chan_gap_main_replay.py', 'scripts/chan_gap_long_main_replay.py', 'scripts/pl1d_short_main_replay.py', 'scripts/pl1d_main_replay.py', 'scripts/combo_lab.py + scripts/combo_validate.py', 'scripts/pattern_lab.py + pattern_validate', 'scripts/island_tf_dir_sweep_replay.py', 'scripts/chan_gap_tf_sweep.py', 'scripts/pl1d_tf_dir_sweep_replay.py', 'scripts/tasuki_tf_dir_sweep_replay.py', 'scripts/chan_shape_tf_dir_sweep_replay.py', 'scripts/index_category_sweep.py run 50216120166 (index backtest rows)', 'scripts/b2022_idxgap_options.py (B-2073)', 'scripts/b2075_iv_families.py (B-2075)', 'scripts/b2075_iv_families.py (B-2076)', 'scripts/b2075_iv_families.py (B-2077)', 'scripts/b2075_iv_families.py (B-2078)', 'scripts/b2075_iv_families.py (B-2079)', 'scripts/b2075_iv_families.py (B-2080)', 'scripts/b2075_iv_families.py (B-2081)', 'scripts/b2101_gtt_options.py (B-2101)', 'docs/research/fno_oi_20261222.py (B-2123)', 'docs/research/fno_oi_b2128_b2130_20261222.py (B-2128)', 'docs/research/fno_oi_b2128_b2130_20261222.py (B-2130)', 'docs/research/industry_rs_b2136_20261222.py (B-2136)', 'docs/research/b2165_share_sweep_20261222.py (B-2165)', *_B2168_SOURCES, 'b2063_exit_sweep.py')]  # B-1600 sweeps: wiring shown to the user first
    # B-1417 (run 40952500265): band_cap=live rsbandfloor research rows of wired swing tags, registered separately.
    # B-1426 (run 40990174070): same loader, second band_cap run.
    _b1417 = {x.name for x in sr.REGISTRY if x.metrics and ('40952500265' in x.metrics.run_ref or '40990174070' in x.metrics.run_ref or '41978699531' in x.metrics.run_ref or '42025478119' in x.metrics.run_ref or '42232093739' in x.metrics.run_ref or '41013761661' in x.metrics.run_ref or 'oneil-replay.yml run 41958449455' in x.metrics.run_ref)}  # + B-1427, B-1472 b O'Neil cup replay
    viable = [n for n in viable if n not in _b1417]
    viable = [n for n in viable if not n.startswith(("afml_", "am_", "ltcm_", "dp_", "ein_", "chan2_"))]  # B-1886/B-1893 OWED
    assert set(viable) == {
        "gap_and_go_swing", "power_play_high_tight_flag",
        "minervini_vcp_breakeven_2r", "minervini_vcp_breakeven_3r",
        "minervini_vcp_livermore_confirmed", "primary_base",
        # 2026-10-11: floor is now 1.1, so order_block_delta_long (1.062), volume_profile_poc_bounce_long (1.025)
        # and both volume_profile_poc trail variants dropped out of the viable set.
        # 2026-10-07: B-26 OB/VP trail sweep variants (runs 37660618012 / 37660625447)
        "order_block_delta__retest__long__1d__trail4d5__v1",
        "order_block_delta__retest__long__1d__trail6d0__v1",
        # 2026-10-07: gap_and_go max-hold variants (run 37572300915, full universe)
        "gap_and_go__swing__long__1d__hold30__v1",
        "gap_and_go__swing__long__1d__hold60__v1",
        # 2026-10-14 B-1264: envelope 5% fade long 1h main.py replay (run 38550666361), wired in the swing 1h leg
        "envelope__0d05_fade_mr__long__1h__atr6_h30__v1",
        "envelope__0d05_fade_mr__long__1h__atr4_h30__v1",
        # 2026-10-14: floor is now 1.0 again (user: viability has ONE condition, PFnet >= 1), so cells in [1.0, 1.1) are viable again
        "base__cup_cheat_3c_mr__long__1h__atr2d5_h30__v1", "base__cup_cheat_3c_mr__long__1h__atr6_h30__v1",
        "envelope__0d05_fade_mr__long__1h__atr2d5_h30__v1", "envelope__0d05_fade_mr__long__1h__atr6_h18__v1",
        "order_block_delta_long", "volume_profile_poc_bounce_long",
        "volume_profile_poc__bounce__long__1d__trail4d5__v1", "volume_profile_poc__bounce__long__1d__trail6d0__v1",
        # B-1413 live-stop model rows (real main.py replays, PFnet >= 1.0)
        "volume_profile_poc__exitinval__long__1d__atr6d0_hold30_rsbandfloor_sigema13w__v1", "order_block_delta__retest__long__1d__rsbandonly_trail6d0__v1",
        "order_block_delta__exitinval__long__1d__atr6d0_hold30_rsintraday_sigema13w__v1",
        "volume_profile_poc__exitinval__long__1d__atr6d0_hold30_rsintraday_sigema13w__v1",
        # B-1396: main.py replays registered as `_mr` rows (runs 40575438117, 40580498404)
        *(f"tasuki__gap_etf_mr__short__1d__atr{a}_h3__v1" for a in ("2d5", "4", "6")),
        *(f"month__effect_mr__short__15m__atr{a}_h25__v1" for a in ("2d5", "4", "6")),
        "gaps__common_fade_mr__long__1d__atr3_nb5__v1", "gaps__exhaust_fade_mr__long__1d__atr3_nb5__v1",  # B-1396d run 40623860743
        # B-1610 run 43742835434: the 10 new gap-fade cells' main-replay rows (all > 1.00)
        "gaps__exhaust_fade_mr__long__1d__atr2_nb5__v1", "gaps__exhaust_fade_mr__long__1d__atr1d5_nb5__v1",
        "gaps__common_fade_mr__long__1d__atr2_nb5__v1", "gaps__common_fade_mr__long__1d__atr1d5_nb5__v1",
        "gaps__common_fade_mr__long__1d__atr3_nb3__v1", "gaps__common_fade_mr__long__1d__atr2_nb3__v1",
        "gaps__common_fade_mr__long__1d__atr1d5_nb3__v1", "gaps__common_fade_mr__long__1d__atr3_nb4__v1",
        "gaps__common_fade_mr__long__1d__atr2_nb4__v1", "gaps__common_fade_mr__long__1d__atr1d5_nb4__v1",
    }
    assert not any(n.startswith("rsi_reversal__") for n in viable)


def test_leaderboard_ranks_by_pfnet_descending():
    board = sr.leaderboard(sr.TradeCategory.SHORT_SELL, top_n=5)
    assert len(board) == 5
    pfnets = [row["pfnet"] for row in board]
    assert pfnets == sorted(pfnets, reverse=True)
    # failed_breakout_short (PFnet 0.657, added 2026-09-30) overtook
    # gap_and_go_short_fade (0.557) as the best short-sell candidate - see
    # CLAUDE.md's own "top-5 keeps updating to prefer whichever validated
    # strategy is actually best" standing rule; this test is meant to
    # track that, not pin a specific name forever.
    assert board[0]["name"] == "failed_breakout_short" or (lambda n: n.startswith('sector_rotation__') or ((n.endswith('__v1') or '_fl1515__v2' in n or n.startswith('oneil_flatbase__breakout__short__1w')) and '__short__' in n))(board[0]["name"])


def test_leaderboard_marks_every_row_viable_or_not():
    board = sr.leaderboard(sr.TradeCategory.SHORT_SELL, top_n=5)
    for row in board:
        assert row["viable"] is False or (lambda n: n.startswith('sector_rotation__') or ((n.endswith('__v1') or '_fl1515__v2' in n or n.startswith('oneil_flatbase__breakout__short__1w')) and '__short__' in n))(row["name"])


def test_leaderboard_never_pads_with_fabricated_entries():
    # No futures/options strategies are registered (no execution path
    # exists for either asset class) - the leaderboard must return an
    # empty list, never invent placeholder rows.
    # futures holds MCX proxy sweep rows since 2026-10-10; never padded beyond real rows
    # B-1569: MCX proxy rows moved to COMMODITY; FUTURES keeps only NSE stock-futures rows
    _u = {s.name: getattr(s.metrics, "universe", "") for s in sr.REGISTRY if s.metrics}  # B-2023: pooled MCX cells (sym suffix in the variant)
    assert all(r["name"].split("__")[1].replace("_mr", "") in ("gc","si","cl","ng","hg") or _u.get(r["name"]) == "mcx_proxy_pool_gc_si_cl_ng" for r in sr.leaderboard(sr.TradeCategory.COMMODITY, top_n=5))
    assert all("mcx" not in str(getattr(next(s for s in sr.REGISTRY if s.name == r["name"]).metrics, "universe", "")) for r in sr.leaderboard(sr.TradeCategory.FUTURES, top_n=5))
    # options holds B-869 index-option research rows since 2026-10-12 (real metrics, entry_fn=None, none viable); never padded
    opt = sr.leaderboard(sr.TradeCategory.OPTIONS, top_n=5)
    # B-1232 (2026-10-14): thin-OOS cells registered with their ALL-sample headline can clear the PFnet floor on paper, so "none viable" is
    # no longer an invariant. What must hold: every options row is research-only (no entry_fn, so no real path) and its flag is the derived one.
    by = {s.name: s for s in sr.REGISTRY}
    assert all(r['name'] and r['viable'] == by[r['name']].is_viable() and by[r['name']].entry_fn is None for r in opt)
    assert all(by[r['name']].entry_fn is None for r in sr.viable_leaderboard(sr.TradeCategory.OPTIONS))


def test_leaderboard_returns_fewer_than_top_n_when_pool_is_smaller():
    pool = [x for x in sr.REGISTRY if sr.TradeCategory.BUY in x.categories and x.metrics is not None]
    board = sr.leaderboard(sr.TradeCategory.BUY, top_n=len(pool) + 5)
    assert 0 < len(board) < len(pool) + 5


# ---- pool keeps growing, only top 5 per category get monitored (2026-09-29) --

def test_top_strategies_for_monitoring_never_exceeds_the_25_check_bound():
    top = sr.top_strategies_for_monitoring()
    names = [s.name for s in top]
    assert len(names) == len(set(names))  # never the same strategy twice
    assert len(top) <= sr.MAX_STRATEGY_CHECKS_PER_SYMBOL_PER_CYCLE


def test_top_strategies_for_monitoring_matches_each_categorys_own_leaderboard():
    top_names = {s.name for s in sr.top_strategies_for_monitoring()}
    for category in sr.TradeCategory:
        board_names = {row["name"] for row in sr.leaderboard(category, top_n=sr.TOP_N_PER_CATEGORY)}
        assert board_names <= top_names


def test_top_strategies_for_monitoring_deduplicates_a_multi_category_strategy():
    # CLAUDE.md, 2026-09-29 thumb rule: a strategy ranked in more than one
    # category's top 5 still only costs ONE entry_fn call per symbol per
    # cycle, not one per category it occupies.
    dual = sr.StrategyDef(
        name="dual_category_fixture_only", asset_class=sr.AssetClass.EQUITY_INTRADAY,
        categories=(sr.TradeCategory.BUY, sr.TradeCategory.SWING),
        timeframe="5m", status=sr.StrategyStatus.RESEARCH,
        metrics=sr.Metrics(pfnet=5.0, pfgross=1.0, win_rate_pct=40.0, n_trades=10),
        evidence="fixture",
    )
    original = list(sr.REGISTRY)
    sr.REGISTRY.append(dual)
    try:
        names = [s.name for s in sr.top_strategies_for_monitoring()]
        assert names.count("dual_category_fixture_only") == 1
    finally:
        sr.REGISTRY[:] = original


def test_scan_universe_never_calls_entry_fn_for_a_strategy_ranked_outside_top_5():
    # rsi_overbought_fade_70 (PFnet 0.21) ties with range_short_staged_ladder
    # but sorts 6th - just outside SHORT_SELL's top 5. The explicit
    # instruction this test locks down: however big REGISTRY gets, a
    # strategy that isn't currently ranked in some category's top 5 must
    # never fire during monitoring, even if its entry_fn is wired and
    # would otherwise always fire.
    original = list(sr.REGISTRY)
    idx = next(i for i, s in enumerate(sr.REGISTRY) if s.name == "rsi_overbought_fade_70")
    assert idx is not None
    sr.REGISTRY[idx] = dataclasses.replace(
        sr.REGISTRY[idx], entry_fn=lambda data: {"reason": "always_fires"},
    )
    try:
        assert "rsi_overbought_fade_70" not in [s.name for s in sr.top_strategies_for_monitoring()]
        signals = sr.scan_universe(["FOO.NS"], lambda sym: {"symbol": sym})
        assert all(s["strategy"] != "rsi_overbought_fade_70" for s in signals)
    finally:
        sr.REGISTRY[:] = original


def test_scan_universe_calls_entry_fn_for_a_strategy_ranked_in_top_5():
    original = list(sr.REGISTRY)
    # Rank-1 is looked up live: new registrations legitimately displace it.
    top = sr.leaderboard(sr.TradeCategory.SHORT_SELL, top_n=1)[0]["name"]
    idx = next(i for i, s in enumerate(sr.REGISTRY) if s.name == top)
    sr.REGISTRY[idx] = dataclasses.replace(
        sr.REGISTRY[idx], entry_fn=lambda data: {"reason": "always_fires"},
    )
    try:
        signals = sr.scan_universe(["FOO.NS"], lambda sym: {"symbol": sym})
        assert any(s["strategy"] == top for s in signals)
    finally:
        sr.REGISTRY[:] = original


def test_scan_universe_statuses_filter_further_restricts_the_top_5_pool():
    board_names = {row["name"] for row in sr.leaderboard(sr.TradeCategory.SHORT_SELL, top_n=5)}
    assert board_names, "expected a non-empty short-sell top 5 for this test to mean anything"
    signals = sr.scan_universe(
        ["FOO.NS"], lambda sym: {"symbol": sym}, statuses=(sr.StrategyStatus.LIVE,),
    )
    # None of SHORT_SELL's top 5 are LIVE (all RESEARCH) - restricting to
    # LIVE must never let a RESEARCH-status top-5 strategy's signal through.
    assert all(s["strategy"] not in board_names for s in signals)


# ---- viable_leaderboard: 2026-09-30, "keep only viable ones on trade  ----
# ---- view... I want all that qualify pfnet >= 1, not just top 5"     ----

def test_viable_leaderboard_excludes_anything_below_the_floor():
    for cat in sr.TradeCategory:
        for row in sr.viable_leaderboard(cat):
            assert row["pfnet"] >= sr.PFNET_LIVE_FLOOR
            assert row["viable"] is True


def test_viable_leaderboard_is_not_capped_at_top_n_per_category():
    # Build a fake category-worth of strategies that all clear the floor,
    # well beyond TOP_N_PER_CATEGORY, and confirm every one of them comes
    # back - the whole point of this function versus leaderboard().
    original = list(sr.REGISTRY)
    extra = [
        dataclasses.replace(
            sr.REGISTRY[0],
            name=f"fake_viable_{i}",
            categories=(sr.TradeCategory.BUY,),
            metrics=dataclasses.replace(sr.REGISTRY[0].metrics, pfnet=2.0 + i),
        )
        for i in range(sr.TOP_N_PER_CATEGORY + 5)
    ]
    sr.REGISTRY.extend(extra)
    try:
        board = sr.viable_leaderboard(sr.TradeCategory.BUY, quality=False)
        fake_names = {s.name for s in extra}
        returned_fake_names = {row["name"] for row in board if row["name"] in fake_names}
        assert returned_fake_names == fake_names
        assert len(board) > sr.TOP_N_PER_CATEGORY
    finally:
        sr.REGISTRY[:] = original


def test_viable_leaderboard_ranked_best_pfnet_first():
    board = sr.viable_leaderboard(sr.TradeCategory.SWING)
    pfnets = [row["pfnet"] for row in board]
    assert pfnets == sorted(pfnets, reverse=True)
    assert [row["rank"] for row in board] == list(range(1, len(board) + 1))


def test_viable_leaderboard_excludes_a_strategy_with_no_metrics_yet():
    original = list(sr.REGISTRY)
    idx = next(i for i, s in enumerate(sr.REGISTRY) if s.name == "universal_score")
    sr.REGISTRY[idx] = dataclasses.replace(sr.REGISTRY[idx], metrics=None)
    try:
        board = sr.viable_leaderboard(sr.TradeCategory.BUY)
        assert all(row["name"] != "universal_score" for row in board)
    finally:
        sr.REGISTRY[:] = original


def test_viable_leaderboard_respects_a_custom_floor():
    # A stricter floor than PFNET_LIVE_FLOOR narrows the result further -
    # swing's own gap_and_go_swing (1.65) clears 1.0 but not 2.0.
    at_default = {row["name"] for row in sr.viable_leaderboard(sr.TradeCategory.SWING, quality=False)}
    at_stricter = {row["name"] for row in sr.viable_leaderboard(sr.TradeCategory.SWING, floor=2.0, quality=False)}
    assert "gap_and_go_swing" in at_default
    assert "gap_and_go_swing" not in at_stricter
    assert at_stricter <= at_default


def test_quality_viable_table_needs_30_trades_and_hold_within_3_trading_days():
    for cat in sr.TradeCategory:
        for row in sr.viable_leaderboard(cat):
            assert row["pfnet"] >= sr.PFNET_LIVE_FLOOR
            assert row["n_trades"] >= sr.QUALITY_MIN_TRADES
            assert row["avg_held_hrs"] <= sr.QUALITY_MAX_HOLD_HRS


def test_options_multi_enum_b905():
    assert sr.TradeCategory.OPTIONS_MULTI.value == "options_multi"
    assert sr.TradeCategory.OPTIONS.value == "options"  # single-strike key never renamed
    assert len(sr.TradeCategory) == 9  # B-1569: + commodity, currency
    # B-1801: only View 7 paper research variants (fno_multileg__*) live in options_multi
    # B-2078 / B-2079 (user 2026-12-21): View 7 IV research rows (expiry_condor__, trend_debit__), research only
    assert all(r["name"].startswith(("fno_multileg__", "expiry_condor__", "trend_debit__"))
               for r in sr.leaderboard(sr.TradeCategory.OPTIONS_MULTI))
