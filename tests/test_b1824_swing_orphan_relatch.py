"""B-1824 (2026-12-02 IST, SAIL.NS): a real 1h-cell swing holding entered at 14:18 lost its signal_state_swing row at
the 14:46 deploy boot. The orphan rebuild latched once per IST day even when it found no orphan, so the row that came
back minutes later never got its exit state (15:05 retry_refused_no_paper_exit). Now the latch is per symbol, and a
placeholder strategy on a re-created real row is recovered from the durable logged entry."""
from unittest.mock import patch

import main
from tests.test_swing_paper_row_orphans import (DAYS, OPENED_AT, SYM, TAG, TRD, _fresh_db, _hourly, _real_row,
                                                _rebuild)


def _entry_event(c, ts=OPENED_AT, tag=TAG):
    c.execute("INSERT INTO real_order_events (ts, symbol, kotak_trading_symbol, leg, event, new_state, detail) "
              "VALUES (?, ?, ?, 'entry', 'confirmed', 'long 2 @ Rs65.50', ?)",
              (ts, SYM, TRD, f"reason: swing entry signal from strategy {tag} passed the PFnet gate"))
    c.commit()


def test_row_that_appears_later_the_same_day_is_still_rebuilt():
    _fresh_db()
    with main.closing(main.get_db()) as c:
        out, *_ = _rebuild(c)  # first tick after the boot: no real row yet
        assert out == []
        _real_row(c)  # the row comes back minutes later
        out, *_ = _rebuild(c)
        st = c.execute("SELECT strategy FROM signal_state_swing WHERE symbol = ?", (SYM,)).fetchone()
    assert out and out[0]["derived"] is True
    assert st["strategy"] == TAG


def test_symbol_is_handled_once_per_day():
    _fresh_db()
    with main.closing(main.get_db()) as c:
        _real_row(c)
        _rebuild(c, held=False)  # not held: handled for today
        out, *_ = _rebuild(c)
    assert out == []


def test_placeholder_strategy_is_recovered_from_the_logged_entry():
    _fresh_db()
    with main.closing(main.get_db()) as c:
        _entry_event(c)
        _real_row(c, strategy="holding_atr_stop", opened_at=OPENED_AT + 1800)  # backfill time, placeholder tag
        out, sync, ex, sl = _rebuild(c)
        st = c.execute("SELECT * FROM signal_state_swing WHERE symbol = ?", (SYM,)).fetchone()
        real = c.execute("SELECT strategy, opened_at, stop_loss FROM real_positions_swing WHERE symbol = ?",
                         (SYM,)).fetchone()
        ev = c.execute("SELECT 1 FROM real_order_events WHERE symbol = ? AND event = 'swing_strategy_recovered'",
                       (SYM,)).fetchone()
    assert out == [{"symbol": SYM, "derived": True, "entry_day": "2026-10-16 10:15", "stop": 64.70}]
    assert st["strategy"] == TAG
    assert real["strategy"] == TAG and real["opened_at"] == OPENED_AT and real["stop_loss"] == 64.70
    assert ev is not None
    ex.assert_not_called()
    sl.assert_not_called()


def test_entry_already_closed_is_not_recovered():
    _fresh_db()
    with main.closing(main.get_db()) as c:
        _entry_event(c)
        c.execute("INSERT INTO real_order_events (ts, symbol, leg, event) VALUES (?, ?, 'exit', 'confirmed')",
                  (OPENED_AT + 60, SYM))
        c.commit()
        _real_row(c, strategy="holding_atr_stop", opened_at=OPENED_AT + 86400)
        out, *_ = _rebuild(c)
        real = c.execute("SELECT strategy FROM real_positions_swing WHERE symbol = ?", (SYM,)).fetchone()
    assert real["strategy"] == "holding_atr_stop"
    assert out == [{"symbol": SYM, "derived": False, "why": "no 1h state rebuild for strategy 'holding_atr_stop'"}]


def test_daily_rebuild_leaves_a_recovered_hourly_row_to_the_1h_rebuild():
    _fresh_db()
    with main.closing(main.get_db()) as c:
        _entry_event(c)
        _real_row(c, strategy="holding_atr_stop", opened_at=OPENED_AT + 1800)
        with patch("main._kotak_holdings_open_by_trdsym", return_value={TRD: {"qty": 2}}), \
                patch("main._sync_signal_state_swing_external"):
            out = main._ensure_daily_swing_state_for_orphans(c, fetch=lambda *a, **k: _hourly(DAYS))
        st = c.execute("SELECT 1 FROM signal_state_swing WHERE symbol = ?", (SYM,)).fetchone()
        real = c.execute("SELECT strategy FROM real_positions_swing WHERE symbol = ?", (SYM,)).fetchone()
    assert out == [] and st is None  # no daily-rule state invented for an hourly cell
    assert real["strategy"] == TAG
