"""B-1791: TECHM 2026-12-01 (1:1 bonus) - Kotak RMS rejected every market SELL of 4 with "Check T1 holdings ...
Available:2" and the exit retry cancelled the resting SL each pass (~280 rejections, bare windows). After one such
rejection the retry keeps the SL and waits 30 min; exit rules (one order, whole qty) are unchanged."""
from contextlib import closing
from unittest.mock import patch

import main
from tests.test_swing_exit_session_gate_b1645 import _db_with_row

T1 = "RMS:Rule: Check T1 holdings including TT/BE/Z/T/TS ,Used:{q}.00, Available:{a}.00  for entity account-***"


def _run(conn, detail, n=2):
    statuses = []
    with patch("main._real_swing_exit_session_open", return_value=True), \
            patch("main._kotak_swing_symbol_still_held", return_value=True), \
            patch("main._close_swing_option_leg"), \
            patch("main._log_real_order_event"), \
            patch("main._log_real_attempt", side_effect=lambda c, s, side, st, **k: statuses.append(st)), \
            patch("kotak_real_orders.cancel_real_order", return_value={"ok": True}) as cancel, \
            patch("kotak_real_orders.place_real_exit", return_value={"ok": False, "detail": detail}) as sell:
        for _ in range(n):
            main._maybe_place_real_swing_exit(conn, "TESTSTOCK.NS", reason="retry of paper swing exit already recorded")
    return sell.call_count, cancel.call_count, statuses


def test_t1_partial_rejection_holds_sl_and_skips_retry():
    main._SWING_EXIT_T1_BLOCK.clear()
    with closing(_db_with_row()) as conn:
        conn.execute("UPDATE real_positions_swing SET qty = 4 WHERE symbol='TESTSTOCK.NS'")
        conn.commit()
        q = 4
        sells, cancels, st = _run(conn, T1.format(q=q, a=q - 1))
    assert sells == 1 and cancels <= 1  # second pass sends nothing and cancels nothing
    assert "skipped_exit_t1_unsellable" in st
    main._SWING_EXIT_T1_BLOCK.clear()


def test_block_expires_after_30_min():
    main._SWING_EXIT_T1_BLOCK.clear()
    with closing(_db_with_row()) as conn:
        q = int(conn.execute("SELECT qty FROM real_positions_swing WHERE symbol='TESTSTOCK.NS'").fetchone()[0])
        main._SWING_EXIT_T1_BLOCK["TESTSTOCK.NS"] = (0.0, q - 1, q)  # stale
        sells, _, _ = _run(conn, "other", n=1)
    assert sells == 1
    main._SWING_EXIT_T1_BLOCK.clear()


def test_other_rejections_still_retry():
    main._SWING_EXIT_T1_BLOCK.clear()
    with closing(_db_with_row()) as conn:
        sells, _, st = _run(conn, "OMS: Trading session is in Transition")
    assert sells == 2 and "skipped_exit_t1_unsellable" not in st
