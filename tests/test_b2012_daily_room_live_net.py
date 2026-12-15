"""B-2012 (user 2026-12-15 "Go with live amount on Kotak, as A"): with no saved cap, today's real buy room is live
Kotak Net as is. Net already falls by every buy, so today's spend must not be subtracted a second time."""
import inspect
import os
import tempfile
from contextlib import closing
from unittest.mock import patch

import main


def _fresh_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    main.DB_PATH = path
    main.init_db()


def test_live_mode_room_is_live_net_without_second_subtraction():
    # 14-Dec evidence: Net Rs24,967.65 after Rs15,858.45 of buys; old room Rs9,109.20
    _fresh_db()
    with closing(main.get_db()) as conn, \
            patch.object(main, "get_scheduler_capital_inr", return_value=24967.65), \
            patch.object(main, "_real_today_spent_inr", return_value=15858.45):
        assert main._real_daily_remaining_inr(conn) == 24967.65


def test_live_mode_follows_deposit_and_withdrawal():
    _fresh_db()
    with closing(main.get_db()) as conn, \
            patch.object(main, "_real_today_spent_inr", return_value=5000.0):
        for net in (30000.0, 45000.0, 12000.0):
            with patch.object(main, "get_scheduler_capital_inr", return_value=net):
                assert main._real_daily_remaining_inr(conn) == net


def test_saved_fixed_cap_still_subtracts_today_spend():
    _fresh_db()
    with closing(main.get_db()) as conn:
        conn.execute("INSERT OR REPLACE INTO runtime_settings (key, value) VALUES ('real_daily_cap_inr', 10000)")
        conn.commit()
        with patch.object(main, "get_scheduler_capital_inr", return_value=99999.0), \
                patch.object(main, "_real_today_spent_inr", return_value=4000.0):
            assert main._real_daily_remaining_inr(conn) == 6000.0


def test_every_real_sizing_site_uses_the_helper():
    src = inspect.getsource(main)
    assert "_effective_real_daily_cap_inr(conn) - _real_today_spent_inr(conn)" not in src
    for fn in (main._maybe_place_real_entry, main._maybe_place_real_short_entry):
        assert "_real_daily_remaining_inr(conn)" in inspect.getsource(fn)


def test_per_trade_risk_unchanged():
    # B-2018 thumb rule: the fix must not raise per-trade risk
    assert main.CAPITAL_TRANCHES == 2
    assert main.NSE_STOCK_DEFAULT_PARAMS["risk_pct"] == 1.0
