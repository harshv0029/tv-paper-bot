"""B-1795 (user 2026-12-01): the one exception to one-order exits (B-1762). After Kotak RMS rejects the full exit with
"only N sellable" (T1) on a holding that had a bonus/split applied recently, the N sellable shares are sold now and
the rest stay tracked for the exit retry. Without a recent bonus/split, B-1791's hold applies unchanged."""
import time
from contextlib import closing
from unittest.mock import patch

import main
from tests.test_swing_exit_session_gate_b1645 import _db_with_row

T1 = "RMS:Rule: Check T1 holdings including TT/BE/Z/T/TS ,Used:4.00, Available:3.00  for entity account-***"


def _run(conn, results):
    statuses, sells = [], []

    def _sell(sym, qty):
        sells.append(qty)
        return results.pop(0)
    with patch("main._real_swing_exit_session_open", return_value=True), \
            patch("main._kotak_swing_symbol_still_held", return_value=True), \
            patch("main._close_swing_option_leg"), \
            patch("main._log_real_order_event"), \
            patch("main._sync_real_positions_swing_external"), \
            patch("main._log_real_attempt", side_effect=lambda c, s, side, st, **k: statuses.append((st, k.get("detail")))), \
            patch("kotak_real_orders.cancel_real_order", return_value={"ok": True}), \
            patch("kotak_real_orders.place_real_exit", side_effect=_sell):
        for _ in range(2):
            main._maybe_place_real_swing_exit(conn, "TESTSTOCK.NS", reason="retry of paper swing exit already recorded")
    return sells, statuses


def _setup(conn, ca_ex_date):
    conn.execute("UPDATE real_positions_swing SET qty = 4 WHERE symbol='TESTSTOCK.NS'")
    if ca_ex_date:
        conn.execute("INSERT INTO corporate_action_applied (symbol, ex_date, factor, purpose, source, applied_at) "
                     "VALUES ('TESTSTOCK', ?, 0.5, 'Bonus 1:1', 'nse', ?)", (ca_ex_date, time.time()))
    conn.commit()


OK3 = {"ok": True, "qty": 3, "order_id": "<id>", "fill_price": 100.0, "fill_price_confirmed": True}


def test_bonus_sells_the_sellable_part_and_keeps_the_rest():
    main._SWING_EXIT_T1_BLOCK.clear()
    with closing(_db_with_row()) as conn:
        _setup(conn, main.ist_now().strftime("%Y-%m-%d"))
        sells, st = _run(conn, [{"ok": False, "detail": T1}, OK3])
        row = conn.execute("SELECT qty, sl_order_id FROM real_positions_swing WHERE symbol='TESTSTOCK.NS'").fetchone()
    assert sells == [4, 3]
    assert tuple(row) == (1, None)
    assert any(s == "confirmed" and "B-1795 partial exit" in (d or "") for s, d in st)
    assert "TESTSTOCK.NS" not in main._SWING_EXIT_T1_BLOCK


def test_no_recent_bonus_keeps_b1791_hold():
    main._SWING_EXIT_T1_BLOCK.clear()
    with closing(_db_with_row()) as conn:
        old = (main.ist_now() - main.dt.timedelta(days=main.SWING_EXIT_CA_PARTIAL_DAYS + 5)).strftime("%Y-%m-%d")
        _setup(conn, old)
        sells, st = _run(conn, [{"ok": False, "detail": T1}])
        q = conn.execute("SELECT qty FROM real_positions_swing WHERE symbol='TESTSTOCK.NS'").fetchone()[0]
    assert sells == [4] and q == 4
    assert any(s == "skipped_exit_t1_unsellable" for s, _ in st)
    main._SWING_EXIT_T1_BLOCK.clear()


def test_zero_sellable_never_partial():
    main._SWING_EXIT_T1_BLOCK.clear()
    with closing(_db_with_row()) as conn:
        _setup(conn, main.ist_now().strftime("%Y-%m-%d"))
        main._SWING_EXIT_T1_BLOCK["TESTSTOCK.NS"] = (time.time(), 0, 4)
        row = conn.execute("SELECT * FROM real_positions_swing WHERE symbol='TESTSTOCK.NS'").fetchone()
        assert main._swing_exit_ca_partial_qty(conn, "TESTSTOCK.NS", row) == 0
    main._SWING_EXIT_T1_BLOCK.clear()
