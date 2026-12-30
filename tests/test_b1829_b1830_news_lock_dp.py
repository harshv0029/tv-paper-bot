"""B-1829 (user 2026-12-02 "Yes"): a news profit-lock stop sits at/below entry or >= entry +1.0%, never in between
(ENRIN 02-Dec: stop at entry +0.75% exited -0.10% net after the 0.8% cost). B-1830 (user 2026-12-02 "Yes"): a real
news buy under the DP minimum notional is skipped before anything else (all 4 such attempts were refused anyway)."""
from unittest.mock import patch

import main
import pytest

@pytest.fixture(autouse=True)
def _news_real_entries_on(monkeypatch):
    """B-2254 switched new real news entries off; the order path itself stays tested."""
    monkeypatch.setattr(main, "NEWS_REAL_ENTRIES", True)

f = main._news_trail_stop


def test_long_lock_inside_cost_gap_sits_at_entry():
    assert f("long", 100.0, 97.0, 101.25) == 100.0  # was 100.75


def test_long_lock_past_gap_trails_normally():
    assert f("long", 100.0, 97.0, 101.6) == 101.1


def test_long_no_move_keeps_stop_and_never_loosens():
    assert f("long", 100.0, 97.0, 99.0) == 97.0
    assert f("long", 100.0, 101.2, 101.25) == 101.2


def test_short_mirror():
    assert f("short", 100.0, 103.0, 98.75) == 100.0
    assert f("short", 100.0, 103.0, 98.4) == 98.9


def test_news_buy_under_dp_floor_is_skipped_first():
    with patch("main._log_real_attempt") as la, patch("main._news_take_paper_owner") as own:
        assert main._news_real_open(None, "ASHOKLEY.NS", "long", 150.0, 145.0, 0.0) is False
    own.assert_not_called()
    assert la.call_args[0][3] == "skipped_dp_min_notional"
