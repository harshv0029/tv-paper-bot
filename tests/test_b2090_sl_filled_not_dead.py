"""B-2090 (LAURUSLABS 2026-12-22): a stop that filled at Kotak ("complete") is not a dead stop. No new stop, no forced exit, no
"found dead" row while the position is closed or unreadable; the old path still protects shares that stay open."""
import os
import tempfile
from contextlib import closing
from unittest.mock import MagicMock, patch

import pytest

import main

CASES = [("real_positions", "signal_state", "long", main._maybe_sync_real_stop_loss, "_kotak_symbol_still_open", "S", 97.0),
         ("real_positions_short", "signal_state_short", "short", main._maybe_sync_real_stop_loss_short,
          "_kotak_symbol_still_open_short", "B", 103.0)]


@pytest.fixture(params=CASES, ids=["long", "short"])
def pos(request, monkeypatch):
    table, paper, status, sync, open_fn, side, stop = request.param
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    main._SL_FILL_SEEN.clear()
    day = main.ist_now().strftime("%Y-%m-%d")
    conn = main.get_db()
    conn.execute(f"INSERT INTO {table} (symbol, kotak_trading_symbol, qty, entry_price, entry_order_id, opened_at, day, "
                 "sl_order_id, sl_trigger_price) VALUES ('AAA.NS','AAA-EQ',5,100,'E1',?,?,'SL1',?)", (main.time.time(), day, stop))
    conn.execute(f"INSERT INTO {paper} (symbol, day, status, entry_price, stop_loss, initial_stop_loss, target, qty, entry_ts, "
                 "fx_to_inr, interval) VALUES ('AAA.NS',?,?,100,?,?,NULL,5,?,1.0,'5m')", (day, status, stop, stop, main.time.time()))
    conn.execute("INSERT INTO real_order_events (ts, symbol, kotak_trading_symbol, leg, event, order_id) "
                 "VALUES (?, 'AAA.NS', 'AAA-EQ', 'sl', 'placed', 'SL1')", (main.time.time(),))
    conn.commit()
    order = {"nOrdNo": "SL1", "trdSym": "AAA-EQ", "ordSt": "complete", "avgPrc": str(stop), "trnsTp": side, "qty": 5,
             "prcTp": "SL", "trgPrc": str(stop)}
    place = MagicMock(return_value={"ok": True, "order_id": "SL2", "trigger_price": stop})
    exits = MagicMock()
    for n in ("_place_real_stop_loss_with_retry_short", "_place_real_stop_loss_with_retry"):
        if hasattr(main, n):
            monkeypatch.setattr(main, n, place)
    monkeypatch.setattr("kotak_real_orders.place_real_stop_loss", place)
    monkeypatch.setattr("kotak_real_orders.cancel_existing_resting_sl_short", lambda *a, **k: None)
    monkeypatch.setattr(main, "_maybe_place_real_exit", exits)
    monkeypatch.setattr(main, "_maybe_place_real_short_exit", exits)
    monkeypatch.setattr(main.time, "sleep", lambda *_: None)
    p = type("P", (), {})()
    p.conn, p.table, p.order, p.place, p.exits = conn, table, order, place, exits
    p.set_open = lambda v: monkeypatch.setattr(main, open_fn, lambda *a, **k: v)

    def run():
        with patch("kotak_neo.order_report", return_value={"data": [order]}), patch("kotak_neo.positions", return_value={"data": []}):
            sync(conn, "AAA.NS")
    p.run = run
    p.events = lambda: [r[0] for r in conn.execute("SELECT event FROM real_order_events WHERE symbol='AAA.NS' ORDER BY id")]
    p.sl = lambda: conn.execute(f"SELECT sl_order_id FROM {table}").fetchone()[0]
    yield p
    conn.close()


@pytest.mark.parametrize("still_open", [False, None])
def test_filled_stop_is_left_alone_and_logged_once(pos, still_open):
    pos.set_open(still_open)
    for _ in range(3):
        pos.run()
    main._SL_FILL_SEEN["SL1"] -= 600  # however long the reconcile takes
    pos.run()
    pos.place.assert_not_called()
    pos.exits.assert_not_called()
    assert pos.events() == ["placed", "filled"] and pos.sl() == "SL1"


def test_shares_still_open_after_the_settle_time_are_protected_again(pos):
    pos.set_open(True)
    pos.run()
    pos.place.assert_not_called()  # positions can lag the fill by a few seconds
    main._SL_FILL_SEEN["SL1"] -= main.SL_FILL_SETTLE_S + 1
    pos.run()
    pos.place.assert_called_once()
    assert pos.sl() == "SL2"


def test_rejected_stop_is_still_replaced_at_once(pos):
    pos.set_open(True)
    pos.order["ordSt"] = "rejected"
    pos.run()
    pos.place.assert_called_once()
    assert "found_dead_on_reconcile" in pos.events()


def test_align_keeps_a_filled_stop_and_clears_a_rejected_one(pos):
    main._align_intraday_sl_rows_to_kotak(pos.conn, [pos.order])
    assert pos.sl() == "SL1"
    main._align_intraday_sl_rows_to_kotak(pos.conn, [dict(pos.order, ordSt="rejected")])
    assert pos.sl() is None
