"""Tests for /strategy-info (2026-09-30, explicit user instruction: "I
want to get those dashed cells filled too... which strategy and what are
details of that strategy... Work on it. Why it was not filled. No
excuses"). Unlike /strategy-leaderboard (top-N-per-category only), this
returns EVERY registered strategy so a live trade's own strategy is
never "missing" just because it's outside its category's current top 5
- see strategy_registry.all_strategies_info()'s own docstring for why
that distinction matters (range_short_staged_ladder is the real wired
RANGE-regime short exit but doesn't rank in short_sell's top 5)."""
import strategy_registry as sr
import main


def test_returns_one_entry_per_registered_strategy():
    result = main.strategy_info()
    assert set(result.keys()) == {s.name for s in sr.REGISTRY}


def test_matches_the_real_registry_all_strategies_info(monkeypatch):
    # B-397 adds real_n / real_pfnet from closed real trades: another test in this worker may have left such rows
    monkeypatch.setitem(main._UPDATED_PFNET_STATUS, "rows", {})
    # same data plus the Remarks-column text, which main attaches only to wired tags (B-397)
    wired = set(main._STRATEGY_TAG_TO_REGISTRY_NAME.values())
    assert main.strategy_info() == sr.all_strategies_info(conditions_for=wired)
    base = sr.all_strategies_info()
    assert {k: {f: v for f, v in d.items() if f != "entry_conditions"} for k, d in main.strategy_info().items()} == base


def test_a_strategy_outside_its_categorys_top_n_still_has_real_metrics():
    # range_short_staged_ladder (PFnet 0.21) does not rank in short_sell's
    # current top 5 (see test_strategy_leaderboard_endpoint.py's own top5
    # list) - it must still show up here with its real numbers, not be
    # silently dropped the way /strategy-leaderboard alone would.
    result = main.strategy_info()
    row = result["range_short_staged_ladder"]
    assert row["pfnet"] == 0.21
    assert row["win_rate_pct"] == 44.9
    assert row["category"] is None
    assert row["rank"] is None
    assert row["categories"] == ["short_sell"]


def test_a_top_ranked_strategy_reports_its_category_and_rank():
    result = main.strategy_info()
    # The leaderboard is a growing pool (CLAUDE.md 2026-09-29), so read the live #1
    # instead of hardcoding a name that later registrations can displace.
    top = sr.leaderboard(sr.TradeCategory.BUY)[0]["name"]
    row = result[top]
    assert row["category"] == "buy"
    assert row["rank"] == 1


def test_every_row_carries_viable_and_never_fabricates_metrics_for_unvalidated_strategies():
    result = main.strategy_info()
    first = {}   # one lookup table: a search per row took over 10 minutes at 150,000 rows
    for s in sr.REGISTRY:
        first.setdefault(s.name, s)
    for name, row in result.items():
        s = first[name]
        assert row["viable"] == s.is_viable()
        if s.metrics is None:
            assert row["pfnet"] is None and row["win_rate_pct"] is None
