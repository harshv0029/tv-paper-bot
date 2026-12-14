"""B-1977 (code review 2026-12-14): a real exit cancels EVERY open order on its side and product from Kotak's live
book (not only the stored SL/target ids), re-reads to confirm, and defers the market order when any is still live."""
import sqlite3
import types

import kotak_real_orders
import main


def _book(rows):
    return types.SimpleNamespace(login=lambda: types.SimpleNamespace(order_report=lambda: {"data": rows}))


def test_product_filter_spares_swing_cnc_stop(monkeypatch):
    rows = [{"trdSym": "ABC-EQ", "trnsTp": "S", "ordSt": "trigger pending", "nOrdNo": "1", "prod": "MIS"},
            {"trdSym": "ABC-EQ", "trnsTp": "S", "ordSt": "trigger pending", "nOrdNo": "2", "prod": "CNC"},
            {"trdSym": "ABC-EQ", "trnsTp": "B", "ordSt": "open", "nOrdNo": "3", "prod": "MIS"}]
    monkeypatch.setattr(kotak_real_orders, "kotak_neo", _book(rows))
    cancelled = []

    def _cancel(oid):
        cancelled.append(oid)
        rows[:] = [r for r in rows if r["nOrdNo"] != oid]
        return {"ok": True}
    monkeypatch.setattr(kotak_real_orders, "cancel_real_order", _cancel)
    res = kotak_real_orders._cancel_all_open_orders("ABC-EQ", "S", "MIS")
    assert res["ok"] and cancelled == ["1"]  # CNC swing stop and the BUY untouched
    res = kotak_real_orders._cancel_all_open_orders("ABC-EQ", "B", "MIS")
    assert res["ok"] and cancelled == ["1", "3"]


def test_buy_side_not_ok_when_still_live(monkeypatch):
    rows = [{"trdSym": "ABC-EQ", "trnsTp": "B", "ordSt": "trigger pending", "nOrdNo": "7", "prod": "MIS"}]
    monkeypatch.setattr(kotak_real_orders, "kotak_neo", _book(rows))
    monkeypatch.setattr(kotak_real_orders, "cancel_real_order", lambda oid: {"ok": False, "detail": "x"})
    res = kotak_real_orders._cancel_all_open_orders("ABC-EQ", "B")
    assert res["ok"] is False and res["remaining"] == ["7"]


def test_long_exit_deferred_when_sell_not_cancelled(monkeypatch):
    row = {"symbol": "ABC.NS", "kotak_trading_symbol": "ABC-EQ", "qty": 10, "entry_price": 100.0,
           "sl_order_id": "1", "target_order_id": None, "sl_trigger_price": 95.0, "target_price": None,
           "product": "MIS", "strategy": "x"}
    sent, events = [], []
    monkeypatch.setattr(kotak_real_orders, "place_real_exit", lambda *a, **k: sent.append(a) or {"ok": True})
    monkeypatch.setattr(kotak_real_orders, "cancel_all_open_sells",
                        lambda t, exit_qty=0, product=None: {"ok": False, "remaining": ["1"], "detail": "live"})
    monkeypatch.setattr(main, "_log_real_order_event", lambda *a, **k: events.append(a[3]))
    # drive only the cancel-then-sell tail: run the real function with its pre-checks satisfied
    _run_long_exit(monkeypatch, row)
    assert sent == [] and "exit_deferred" in events


def _run_long_exit(monkeypatch, row):
    import os
    import tempfile
    from contextlib import closing
    fd, path = tempfile.mkstemp(suffix=".db"); os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "_kotak_symbol_still_open", lambda *a, **k: True)
    monkeypatch.setattr(main, "category_market_open", lambda *a, **k: True)
    with closing(main.get_db()) as conn:
        conn.execute("INSERT INTO real_positions (symbol, kotak_trading_symbol, qty, entry_price, entry_order_id, "
                     "opened_at, day, sl_order_id, product) VALUES ('ABC.NS','ABC-EQ',10,100.0,'E1',?, '2026-12-14',"
                     "'1','MIS')", (main.time.time(),))
        conn.commit()
        main._maybe_place_real_exit(conn, row["symbol"], reason="test")
        assert conn.execute("SELECT COUNT(*) FROM real_positions").fetchone()[0] == 1  # row kept for the retry
