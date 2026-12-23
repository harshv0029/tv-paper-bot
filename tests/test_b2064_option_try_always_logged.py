"""B-2064: after a filled intraday buy or short, the option try always leaves a row: bought, or why not."""
from unittest.mock import patch

import pytest

import main


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "o.db"))
    main.init_db()
    main._real_fo_skip_last.clear()
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda *a: True)
    monkeypatch.setattr(main, "is_real_swing_trading_enabled", lambda *a: True)
    monkeypatch.setattr(main, "_swing_option_underlying", lambda s: "HAL")
    monkeypatch.setattr(main, "_swing_real_entry_session_open", lambda: True)
    with patch("nse_fo_chain.kotak_has_no_fo", return_value=False):
        c = main.get_db()
        yield c
        c.close()


def _rows(c):
    return [tuple(r) for r in c.execute("SELECT leg_key, status, detail FROM real_fo_trades")]


def test_closed_session_is_logged_for_buy_and_short_only(db, monkeypatch):
    monkeypatch.setattr(main, "_swing_real_entry_session_open", lambda: False)
    main._maybe_place_short_option_leg(db, "HAL.NS", "t")
    main._maybe_place_buy_option_leg(db, "HAL.NS", "t")
    main._maybe_place_swing_option_leg(db, "HAL.NS", "t")  # the off-hours swing pass stays quiet
    assert [r[:2] for r in _rows(db)] == [("HAL:PUT", "skipped_market_closed"), ("HAL:CALL", "skipped_market_closed")]


def test_an_error_is_logged_with_its_text(db, monkeypatch):
    monkeypatch.setattr(main, "_is_strategy_viable_for_real_money", lambda *a, **k: 1 / 0)
    main._maybe_place_short_option_leg(db, "HAL.NS", "tag_x")
    (leg, status, detail), = _rows(db)
    assert (leg, status) == ("HAL:PUT", "skipped_error") and "ZeroDivisionError" in detail and "tag_x" in detail


def test_an_error_after_the_buy_is_not_called_a_skip(db, monkeypatch):
    def bought_then_failed(*a, **k):
        db.execute("INSERT INTO real_fo_positions (leg_key, underlying, strategy_tag, kotak_trading_symbol, instrument_token, "
                   "exchange_segment, expiry, strike, lot_size, qty, entry_price, entry_order_id, opened_at, day) "
                   "VALUES ('HAL:PUT', 'HAL', 's', 'X', '1', 'nse_fo', 'd', 1, 1, 1, 1, 'o', 1, 'd')")
        raise RuntimeError("later")
    monkeypatch.setattr(main, "_is_strategy_viable_for_real_money", bought_then_failed)
    main._maybe_place_short_option_leg(db, "HAL.NS", "t")
    assert _rows(db) == []


def test_a_failing_log_never_raises(db, monkeypatch):
    monkeypatch.setattr(main, "_is_strategy_viable_for_real_money", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(main, "_log_real_fo_attempt", lambda *a, **k: 1 / 0)
    assert main._maybe_place_short_option_leg(db, "HAL.NS", "t") is None
