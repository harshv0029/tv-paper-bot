"""B-1782 (IRCTC/BANKINDIA 30-Nov, ~23 cycles each, ~5 h unprotected): the time-exit / breach-exit caller marks its own
close in flight inside cancel_all_open_sells (B-1581), then calls _maybe_place_real_swing_exit, whose B-1736 duplicate
guard saw that mark and never sent the SELL; the 5-min backfill re-placed the stop and the sweep cancelled it again.
A cancel_mark must not block the caller's own close, but a sent SELL (order id) still does."""
from contextlib import closing
from unittest.mock import patch

import kotak_real_orders
import main
from tests.test_swing_exit_session_gate_b1645 import _db_with_row


def _exit_with_mark(**mark):
    kotak_real_orders.note_exit_in_flight("TESTSTOCK-EQ", "S", 1, **mark)
    try:
        with closing(_db_with_row()) as conn, \
                patch("main._real_swing_exit_session_open", return_value=True), \
                patch("main._kotak_swing_symbol_still_held", return_value=True), \
                patch("main._close_swing_option_leg"), \
                patch("main._log_real_order_event"), \
                patch("kotak_real_orders.cancel_real_order"), \
                patch("kotak_real_orders.place_real_exit",
                      return_value={"ok": False, "order_id": None, "detail": "test"}) as sell:
            main._maybe_place_real_swing_exit(conn, "TESTSTOCK.NS", reason="time_exit_backstop: test")
            return sell.call_count
    finally:
        kotak_real_orders.clear_exit_in_flight("TESTSTOCK-EQ", "S")


def test_own_cancel_mark_does_not_block_the_close():
    assert _exit_with_mark(cancel_mark=True) == 1


def test_a_sent_sell_still_blocks_a_second_one():
    assert _exit_with_mark(order_id="X9") == 0


def test_cancel_sweep_sets_a_cancel_mark_that_still_blocks_a_new_stop(monkeypatch):
    monkeypatch.setattr(kotak_real_orders, "_cancel_all_open_sells", lambda t: {"ok": True, "cancelled": []})
    try:
        assert kotak_real_orders.cancel_all_open_sells("TESTSTOCK-EQ", exit_qty=3)["ok"]
        e = kotak_real_orders._exit_in_flight("TESTSTOCK-EQ", "S")
        assert e["cancel_mark"] is True and e["qty"] == 3
        assert kotak_real_orders._in_flight_close_qty([], "TESTSTOCK-EQ", "S") == 3  # B-1581 stop guard unchanged
    finally:
        kotak_real_orders.clear_exit_in_flight("TESTSTOCK-EQ", "S")
