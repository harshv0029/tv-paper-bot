"""B-1976 (code review 2026-12-14): the kill switch pauses BEFORE it closes, checks Kotak before selling a real
long, and never sends a market sell while an open sell order it could not cancel is still live."""
import os
import tempfile
import time
from contextlib import closing
from unittest.mock import patch

import kotak_real_orders
import main


def _db_with_long(sym="ABC.NS", trd="ABC-EQ"):
    fd, path = tempfile.mkstemp(suffix=".db"); os.close(fd)
    main.DB_PATH = path
    main.init_db()
    with closing(main.get_db()) as conn:
        conn.execute("INSERT INTO real_positions (symbol, kotak_trading_symbol, qty, entry_price, entry_order_id, "
                     "opened_at, day, sl_order_id, product) VALUES (?, ?, 10, 100.0, 'E1', ?, '2026-12-14', '1', 'MIS')",
                     (sym, trd, time.time()))
        conn.commit()


def _rows():
    with closing(main.get_db()) as conn:
        return conn.execute("SELECT COUNT(*) FROM real_positions").fetchone()[0]


def test_kill_pauses_before_closing():
    _db_with_long()
    seen = {}

    def fake_close(conn, reason):
        seen["enabled"] = conn.execute("SELECT enabled FROM trading_control WHERE id = 1").fetchone()[0]
        return {}
    with patch.object(main, "_force_close_all_positions", side_effect=fake_close):
        main.set_trading_control(action="kill")
    assert seen["enabled"] == 0


def test_kill_clears_row_kotak_shows_flat_without_selling():
    _db_with_long()
    sent = []
    with patch.object(main, "_kotak_symbol_still_open", return_value=False), \
            patch.object(kotak_real_orders, "place_real_exit", side_effect=lambda *a, **k: sent.append(a)), \
            patch.object(kotak_real_orders, "cancel_all_open_sells", return_value={"ok": True, "cancelled": []}):
        with closing(main.get_db()) as conn:
            main._force_close_all_positions(conn, "test")
            conn.commit()
    assert sent == [] and _rows() == 0


def test_kill_no_sell_when_open_sell_not_cancelled():
    _db_with_long()
    sent = []
    with patch.object(main, "_kotak_symbol_still_open", return_value=True), \
            patch.object(kotak_real_orders, "place_real_exit", side_effect=lambda *a, **k: sent.append(a)), \
            patch.object(kotak_real_orders, "cancel_all_open_sells",
                         return_value={"ok": False, "remaining": ["1"], "detail": "live"}):
        with closing(main.get_db()) as conn:
            out = main._force_close_all_positions(conn, "test")
            conn.commit()
    assert sent == [] and _rows() == 1
    failed = out.get("real_close_failed") or []
    assert any(f["kotak_trading_symbol"] == "ABC-EQ" for f in failed), out


def test_kill_sells_after_confirmed_cancel():
    _db_with_long()
    sent = []
    with patch.object(main, "_kotak_symbol_still_open", return_value=None), \
            patch.object(kotak_real_orders, "place_real_exit",
                         side_effect=lambda *a, **k: sent.append((a, k)) or {"ok": True, "order_id": "9"}), \
            patch.object(kotak_real_orders, "cancel_all_open_sells", return_value={"ok": True, "cancelled": ["1"]}):
        with closing(main.get_db()) as conn:
            main._force_close_all_positions(conn, "test")
            conn.commit()
    assert sent and sent[0][0] == ("ABC-EQ", 10) and sent[0][1] == {"product": "MIS"} and _rows() == 0
