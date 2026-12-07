"""B-1856 (user 2026-12-03 "make it 5 second"): the real single-strike option SL trails every 5 s off the tick-built
premium high, through the same governance pass, and never calls Kotak when no raise is due."""
import os
import tempfile
from contextlib import closing

import pytest

import main


@pytest.fixture
def db(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "kotak_real_orders_closing_session", lambda: False)
    calls = []
    monkeypatch.setattr(main, "_sync_real_fo_option_sl", lambda c, k, reason="": calls.append((k, reason)) or "modified")
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO real_fo_positions (leg_key, underlying, kotak_trading_symbol, exchange_segment, qty, "
                  "entry_price, peak_price, sl_trigger_price, sl_order_id, opened_at, day, strategy_tag, trail_dist, "
                  "instrument_token) VALUES ('L1','NIFTY','NIFTYX','nse_fo',75,100,100,98,'S1',1.0,'2026-12-03',?,2.0,'T1')",
                  (main.FNO_V6_REAL_TAG_PREFIX + "x",))
        c.commit()
    return calls


def _feed(monkeypatch, high):
    monkeypatch.setattr(main, "_option_feed_high_since", lambda conn, row: high)


def test_raise_due_runs_governance_pass(db, monkeypatch):
    monkeypatch.setattr(main, "FNO_V6_REAL_CLOSE_TRAIL", False)  # B-1897: View 6 legs use the 5m close trail now
    _feed(monkeypatch, 105.0)  # trail 2.0 -> desired 103 > 98
    with closing(main.get_db()) as c:
        out = main._fo_option_fast_trail_pass(c)
    assert out == [("L1", "modified")] and "B-1856" in db[0][1]


def test_no_raise_no_kotak(db, monkeypatch):
    _feed(monkeypatch, 100.05)  # desired 98.05: under the B-1737 0.10% step of 98
    with closing(main.get_db()) as c:
        assert main._fo_option_fast_trail_pass(c) == [] and db == []
    _feed(monkeypatch, None)
    with closing(main.get_db()) as c:
        assert main._fo_option_fast_trail_pass(c) == [] and db == []


def test_skips_closing_session_and_switch_off(db, monkeypatch):
    _feed(monkeypatch, 110.0)
    monkeypatch.setattr(main, "kotak_real_orders_closing_session", lambda: True)
    with closing(main.get_db()) as c:
        assert main._fo_option_fast_trail_pass(c) == []
    monkeypatch.setattr(main, "kotak_real_orders_closing_session", lambda: False)
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: False)
    with closing(main.get_db()) as c:
        assert main._fo_option_fast_trail_pass(c) == [] and db == []


def test_no_sl_on_record_left_to_tick(db, monkeypatch):
    _feed(monkeypatch, 110.0)
    with closing(main.get_db()) as c:
        c.execute("UPDATE real_fo_positions SET sl_trigger_price = NULL")
        c.commit()
        assert main._fo_option_fast_trail_pass(c) == []


def test_desired_rule_matches_tiers():
    r = {"entry_price": 100.0, "strategy_tag": "single_leg_y", "trail_dist": None}
    assert main._fo_option_desired_trigger(r, 100.0, 0) == 100 * (1 - main.FO_OPTION_INITIAL_STOP_PCT / 100)
    hi = 100 * (1 + main.FO_OPTION_TRAIL_ARM_PCT / 100) + 5
    assert main._fo_option_desired_trigger(r, hi, 0) == hi * (1 - main.FO_OPTION_TRAIL_PCT / 100)
    assert main._fo_option_desired_trigger(r, hi, 999.0) == 999.0  # never lowers


def test_lock_and_cadence():
    assert main.FO_OPTION_FAST_TRAIL_SECONDS == 5
    assert main._fo_option_sl_lock.acquire(blocking=False)
    main._fo_option_sl_lock.release()
    sleeps, waits = [], []
    main._fo_option_fast_trail_loop(sleep=sleeps.append, rounds=2, wait=waits.append)
    assert len(sleeps) == 2 and all(0 < x <= 1.0 for x in sleeps) and waits == [4.0, 4.0]


def test_new_high_tick_on_watched_token_wakes_loop():
    import kotak_fo_candle_feed as f
    f._in_progress_candles.pop("TW", None)
    f.watch_tokens = {"TW"}
    f.high_event.clear()
    f.apply_tick("TW", 100.0, 1000.0, {})
    assert f.high_event.is_set()
    f.high_event.clear()
    f.apply_tick("TW", 99.0, 1001.0, {})  # not a new high
    assert not f.high_event.is_set()
    f.apply_tick("TW", 101.0, 1002.0, {})
    assert f.high_event.is_set()
    f.high_event.clear()
    f.apply_tick("OTHER", 500.0, 1000.0, {})  # not an open leg
    assert not f.high_event.is_set()
    f.watch_tokens = set()
    f._in_progress_candles.pop("TW", None)
    f._in_progress_candles.pop("OTHER", None)


def test_pass_publishes_watch_tokens(db, monkeypatch):
    import kotak_fo_candle_feed as f
    _feed(monkeypatch, None)
    with closing(main.get_db()) as c:
        main._fo_option_fast_trail_pass(c)
    assert f.watch_tokens == {"T1"}
    f.watch_tokens = set()
