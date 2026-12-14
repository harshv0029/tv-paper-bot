"""Batch A (code review 2026-12-14): B-1978 swing time exit no double netting, B-1980 limits() failure never skips
governance, B-1981 option exit re-reads the book before the SELL, B-1984 a stop cancelled right after placing is not
ok, B-1986 the kill switch closes real positions before the paper bookkeeping."""
import datetime as dt
import inspect
import os
import tempfile
import time
from contextlib import closing
from unittest.mock import MagicMock, patch

import kotak_real_orders
import main


def _fresh_db():
    fd, path = tempfile.mkstemp(suffix=".db"); os.close(fd)
    main.DB_PATH = path
    main.init_db()


# ---- B-1978 -------------------------------------------------------------------------------------------------------
def test_swing_time_exit_sells_net_held_qty_once_b1978():
    _fresh_db()
    with closing(main.get_db()) as conn:
        conn.execute("INSERT INTO real_positions_swing (symbol, kotak_trading_symbol, qty, entry_price, entry_order_id, "
                     "opened_at, day, stop_loss) VALUES ('ABC.NS', 'ABC-EQ', 5, 100.0, 'E1', ?, '2026-12-10', 90.0)",
                     (time.time(),))
        conn.commit()
        book = [{"trdSym": "ABC-EQ", "trnsTp": "S", "ordSt": "complete", "prod": "CNC", "fldQty": 2, "qty": 2}]
        with patch.object(main, "ist_now", return_value=dt.datetime(2026, 12, 14, 11, 0)), \
             patch.object(main, "_nse_closed_day", return_value=False), \
             patch.object(main, "_kotak_holdings_open_by_trdsym", return_value={"ABC-EQ": {"qty": 3, "gross_qty": 5}}), \
             patch("kotak_neo.order_report", return_value={"data": book}), \
             patch.object(main, "_today_complete_delivery_sells", return_value={"ABC-EQ": 2}), \
             patch.object(kotak_real_orders, "cancel_all_open_sells", return_value={"ok": True, "cancelled": []}) as cx, \
             patch.object(main, "_maybe_place_real_swing_exit") as ex, \
             patch.object(main, "_log_real_order_event"):
            out = main._swing_market_exit_now(conn, "ABC.NS", "time_exit_backstop: test")
        assert cx.call_args.kwargs["exit_qty"] == 3  # was 3 - 2 = 1 (double netting)
        assert conn.execute("SELECT qty FROM real_positions_swing WHERE symbol='ABC.NS'").fetchone()[0] == 3
        ex.assert_called_once()
        assert out["qty"] == 3


# ---- B-1980 -------------------------------------------------------------------------------------------------------
def test_limits_failure_does_not_skip_governance_b1980():
    _fresh_db()
    with patch("kotak_neo.positions", return_value={"data": []}), \
         patch("kotak_neo.limits", side_effect=RuntimeError("limits down")), \
         patch("kotak_neo.order_report", return_value={"data": []}), \
         patch("kotak_neo.holdings", return_value={"data": []}, create=True):
        out = main._reconcile_real_positions_core()
    assert "error" not in out or "limits" not in str(out.get("error"))


# ---- B-1981 -------------------------------------------------------------------------------------------------------
def _fo_row():
    return {"leg_key": "NIFTY:CE", "kotak_trading_symbol": "NIFTYCE", "exchange_segment": "nse_fo", "qty": 75,
            "opened_at": time.time() - 600}


def _fo_close(states):
    import kotak_real_fo_orders
    _fresh_db()
    with closing(main.get_db()) as conn, \
         patch.object(kotak_real_fo_orders, "fetch_kotak_option_state", side_effect=states), \
         patch.object(kotak_real_orders, "cancel_real_order", return_value={"ok": True}), \
         patch.object(kotak_real_fo_orders, "place_real_fo_exit",
                      return_value={"ok": True, "order_id": "X1"}) as sell, \
         patch.object(main, "_log_real_fo_attempt") as log:
        res = main._close_real_fo_option_leg(conn, _fo_row(), "test")
    return res, sell, log


def test_option_exit_deferred_when_stop_still_live_b1981():
    live = {"ok": True, "net_qty": 75, "live_sls": [{"order_id": "S1", "trigger": 10.0}], "book_net": 75}
    res, sell, log = _fo_close([live, live, live])
    assert res is False
    sell.assert_not_called()
    assert any(c.args[3] == "exit_deferred" for c in log.call_args_list)


def test_option_exit_deferred_when_stop_filled_in_window_b1981():
    live = {"ok": True, "net_qty": 75, "live_sls": [{"order_id": "S1", "trigger": 10.0}], "book_net": 75}
    flat = {"ok": True, "net_qty": 0, "live_sls": [], "book_net": 0}
    res, sell, _ = _fo_close([live, live, flat])
    assert res is False
    sell.assert_not_called()


def test_option_exit_sent_when_cancel_confirmed_b1981():
    live = {"ok": True, "net_qty": 75, "live_sls": [{"order_id": "S1", "trigger": 10.0}], "book_net": 75}
    clear = {"ok": True, "net_qty": 75, "live_sls": [], "book_net": 75}
    res, sell, _ = _fo_close([live, live, clear])
    assert res is True
    sell.assert_called_once()


# ---- B-1984 -------------------------------------------------------------------------------------------------------
def _place_with_status(st):
    client = MagicMock()
    client.place_order.return_value = {"nOrdNo": "SL9"}
    with patch("kotak_neo.login", return_value=client), \
         patch.object(kotak_real_orders, "_confirm_order_status", return_value={"status": st, "detail": st, "row": {}}), \
         patch.object(kotak_real_orders, "_tick_size_for", return_value=0.05), \
         patch.object(kotak_real_orders.time, "sleep"):
        return kotak_real_orders._place_real_stop_loss_once("ABC-EQ", 5, 95.0)


def test_stop_cancelled_right_after_placing_is_not_ok_b1984():
    for st in ("cancelled", "expired"):
        res = _place_with_status(st)
        assert res["ok"] is False and res["rejection_kind"] == "cancelled_after_place"


def test_resting_stop_still_ok_b1984():
    res = _place_with_status("trigger pending")
    assert res["ok"] is True and res["status_confirmed"] is True


# ---- B-1986 -------------------------------------------------------------------------------------------------------
def test_kill_closes_real_before_paper_b1986():
    src = inspect.getsource(main._force_close_all_positions)
    assert src.index('SELECT * FROM real_positions"') < src.index("SELECT * FROM signal_state WHERE status = 'long'")
    assert src.index("real_fo_positions") < src.index("SELECT * FROM option_state")


# ---- Batch B: B-1979 / B-1982 -------------------------------------------------------------------------------------
def test_positions_error_dict_does_not_wipe_intraday_rows_b1979():
    _fresh_db()
    with closing(main.get_db()) as conn:
        conn.execute("INSERT INTO real_positions (symbol, kotak_trading_symbol, qty, entry_price, entry_order_id, "
                     "opened_at, day, sl_order_id, product) VALUES ('ABC.NS', 'ABC-EQ', 10, 100.0, 'E1', ?, "
                     "'2026-12-14', '1', 'MIS')", (time.time(),))
        conn.commit()
    with patch("kotak_neo.positions", return_value={"error": "session expired"}), \
         patch("kotak_neo.limits", return_value={}), patch("kotak_neo.order_report", return_value={"data": []}):
        out = main._reconcile_real_positions_core()
    assert "B-1979" in str(out.get("error"))
    with closing(main.get_db()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM real_positions").fetchone()[0] == 1


def test_intraday_ghost_needs_evidence_or_confirmed_absence_b1979():
    main._GHOST_PENDING.clear()
    assert main._ghost_delete_ok("real_positions", "ABC-EQ", set(), now=1000.0, session_ok=True) is False
    assert main._ghost_delete_ok("real_positions", "ABC-EQ", {"ABC-EQ"}, now=1001.0, session_ok=True) is True
    assert main._ghost_bought_today([], [{"trdSym": "XYZ-EQ", "trnsTp": "B", "ordSt": "complete"}]) == {"XYZ-EQ"}


def test_carry_forward_qty_counts_in_option_net_b1982():
    import kotak_real_fo_orders as kfo
    assert kfo._pos_net_qty({"cfBuyQty": "75", "flBuyQty": "0", "cfSellQty": "0", "flSellQty": "0"}) == 75
    assert kfo._pos_net_qty({"flBuyQty": "75", "flSellQty": "25"}) == 50  # no cf fields: unchanged
