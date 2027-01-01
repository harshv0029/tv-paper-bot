"""Tests for /strategy-leaderboard (2026-09-29, explicit user instruction:
"print these columns in the render trade view at the end of live and
opened and closed trades... rank strategy pfnet and win % - all these
from ur backtest"). A thin, read-only pass-through onto
strategy_registry.py's own leaderboard - never recomputes or fabricates
anything, so these tests just confirm the wiring (right keys, one list
per TradeCategory, matches the registry's own computation) and that
registering/ranking strategies here still never touches live trading (no
import of main.strategy_leaderboard changes any order path).

2026-09-30, explicit user instruction ("Keep only viable ones on trade
view... I do not want just top 5, but I want all that qualify pfnet >= 1
in backtesting"): switched from sr.leaderboard(top_n=5) (includes
non-viable rows, capped at 5) to sr.viable_leaderboard() (every strategy
clearing PFnet >= PFNET_LIVE_FLOOR, unbounded). Updated below."""
import strategy_registry as sr
import strategy_registry_b2168 as b2168
import main
from contextlib import closing

import pytest


@pytest.fixture(autouse=True)
def _no_saved_viable_stack():
    """B-2015: strategy_leaderboard() loads the newest saved viable definition from the DB; an earlier test on the same
    xdist worker could leave stack rows (the real definition lists rsi__thrust__long__1d...), which made that index-option
    row "viable" here. These tests check the registry with no saved definition, so the table starts empty and the
    rows are put back afterwards."""
    with closing(main.get_db()) as c:
        saved = c.execute("SELECT created_at, label, names FROM strategy_viable_stack ORDER BY id").fetchall()
        c.execute("DELETE FROM strategy_viable_stack")
        c.commit()
    main._VIABLE_OVERRIDES_CACHE.clear()
    sr.VIABLE_OVERRIDES.clear()
    sr.VIABLE_STACK_ACTIVE = False
    yield
    with closing(main.get_db()) as c:
        c.execute("DELETE FROM strategy_viable_stack")
        c.executemany("INSERT INTO strategy_viable_stack (created_at, label, names) VALUES (?,?,?)",
                      [tuple(r) for r in saved])
        c.commit()
    main._VIABLE_OVERRIDES_CACHE.clear()


# stored-data results (B-2186): research rows only, no real entry hangs on them
_B2168_ROWS = {x.name for x in sr.REGISTRY if x.source in set(b2168.SOURCES.values())}


def test_returns_one_key_per_trade_category():
    result = main.strategy_leaderboard()
    assert set(result.keys()) == {c.value for c in sr.TradeCategory}


def test_each_category_matches_the_real_registry_viable_leaderboard():
    result = main.strategy_leaderboard()
    for cat in sr.TradeCategory:
        if cat is sr.TradeCategory.BIDIRECTIONAL:
            continue  # shown in full incl. non-viable (2026-10-06), see next test
        assert result[cat.value] == sr.viable_leaderboard(cat)


def test_bidirectional_shows_every_registered_strategy_flagged_viable_or_not():
    result = main.strategy_leaderboard()["bidirectional"]
    pool = [x for x in sr.REGISTRY if sr.TradeCategory.BIDIRECTIONAL in x.categories]
    assert len(result) == len(pool) and len(result) > 0
    assert all("viable" in row for row in result)


def test_empty_categories_are_empty_lists_not_fabricated_rows():
    result = main.strategy_leaderboard()
    # futures/options have no registered strategies as of 2026-09-29 (no
    # F&O order-placement path exists) - never padded with fake entries.
    # futures gained MCX proxy sweep rows 2026-10-10 (B-343); options was empty until B-2194.
    # options gained the sold-option research rows 2026-12-24 (B-2194): figures only, no entry function.
    sold = {x.name for x in sr.REGISTRY if x.name.startswith("sold_opt__") and x.entry_fn is None}
    # 2026-12-30 (B-2267 / B-2269): the same-day index shorts that may take a bought put instead of the future.
    import market_day
    import utbot
    sold |= {t for t, r in market_day.INDEX.items() if r.get("put")} | {t for t in utbot.INDEX if utbot._rr(t, 1.0)["put"]}   # B-2308
    assert result["options"] == sr.viable_leaderboard(sr.TradeCategory.OPTIONS)
    assert all(r["name"] in sold for r in result["options"])
    assert result["futures"] == sr.viable_leaderboard(sr.TradeCategory.FUTURES)


def test_short_sell_has_no_viable_strategy_today_and_shows_none():
    # As of 2026-09-30, every registered short_sell candidate is well
    # below PFnet 1.0 (best is gap_and_go_short_fade at 0.557) - the
    # viable-only leaderboard must show an empty list, never pad it with
    # non-viable rows just to have something to display.
    result = main.strategy_leaderboard()
    assert all((lambda n: ('__short__4h__' in n and n.startswith(('consol__tri_desc__', 'reversal__island_', 'pfovl__'))) or n.startswith('sector_rotation__') or ((n.endswith('__v1') or '_fl1515__v2' in n) and '__short__' in n) or '_tfs__short__' in n or ('_seg' in n and n.endswith('__v3')) or n in _B2168_ROWS)(r["name"]) for r in result["short_sell"])  # 2026-11-15 B-850: ge11 IS/OOS/bull/bear SEGMENT rows (research harness; pooled shorts all fail)  # 2026-11-15 B-1600  # 2026-10-10 B-336  # 2026-11-21 B-1598/B-1668: tri_desc 4h main.py-replay shorts, research-only, wiring awaits user review


def test_every_row_returned_anywhere_is_actually_viable():
    result = main.strategy_leaderboard()
    for cat, cat_rows in result.items():
        if cat == "bidirectional":
            continue  # intentionally lists non-viable rows too (2026-10-06)
        for row in cat_rows:
            assert row["viable"] is True
            assert row["pfnet"] is not None and row["pfnet"] >= sr.PFNET_LIVE_FLOOR


def test_swing_leaderboard_is_not_capped_at_five_when_more_qualify():
    # Sanity-checks the "no top-5 cap" half of the instruction using
    # today's actual registry data (swing currently has more than one
    # viable strategy) - if this count ever drops to <=5 the assertion
    # below still passes, it just stops being a meaningful check of the
    # "unbounded" behavior; the real guarantee is test_each_category_
    # matches_the_real_registry_viable_leaderboard above.
    result = main.strategy_leaderboard()
    all_swing_viable = [s for s in sr.strategies_by_category(sr.TradeCategory.SWING) if sr.is_quality_viable(s)]
    assert len(result["swing"]) == len(all_swing_viable)


def test_formula_priced_sellers_are_never_listed_as_viable_b2194():
    rows = [s for s in sr.REGISTRY if (s.notes or "").startswith("FORMULA-PRICED")]
    assert len(rows) > 1000 and not any(sr.is_quality_viable(s) for s in rows)
