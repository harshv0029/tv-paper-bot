"""B-2040 part 1: a filled real entry always ends with a row and a stop, or is closed at market with an alarm."""
import sqlite3
import time
from unittest.mock import patch

import pytest

import main

ROW = {"symbol": "ABC.NS", "kotak_trading_symbol": "ABC-EQ", "qty": 10, "entry_price": 100.0, "entry_order_id": "E1",
       "opened_at": 10_000.0, "day": "2026-12-22", "strategy": "gap_and_go"}


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "e.db"))
    main.init_db()
    monkeypatch.setattr(main, "REAL_ENTRY_ROW_RETRY_SLEEP_S", 0)
    for f in ("_sync_real_positions_external", "_sync_real_positions_short_external", "_sync_real_positions_swing_external",
              "sync_generic_tables_external"):
        monkeypatch.setattr(main, f, lambda *a, **k: None)
    c = main.get_db()
    yield c
    c.close()


def _old(c, table, opened, sl=None, strategy="orphan"):
    c.execute(f"INSERT INTO {table} (symbol, kotak_trading_symbol, qty, entry_price, opened_at, day, strategy, sl_order_id) "
              "VALUES ('ABC.NS', 'ABC-EQ', 10, 99, ?, 'd', ?, ?)", (opened, strategy, sl))
    c.commit()


class _Locked:
    """A connection whose first n INSERTs meet a locked database."""
    def __init__(self, c, n):
        self.c, self.n = c, n

    def execute(self, sql, *a):
        if sql.startswith("INSERT INTO real_positions") and self.n > 0:
            self.n -= 1
            raise sqlite3.OperationalError("database is locked")
        return self.c.execute(sql, *a)

    def __getattr__(self, k):
        return getattr(self.c, k)


def test_a_locked_database_is_retried(db):
    assert main._write_real_entry_row(_Locked(db, 2), "real_positions", ROW, sleep=lambda s: None) == (None, False)
    assert db.execute("SELECT strategy FROM real_positions").fetchone()[0] == "gap_and_go"


def test_a_lock_that_never_clears_is_reported_and_time_bounded(db, monkeypatch):
    err, _ = main._write_real_entry_row(_Locked(db, 99), "real_positions", ROW, sleep=lambda s: None)
    assert "locked" in err
    monkeypatch.setattr(main, "REAL_ENTRY_ROW_MAX_S", -1)
    c = _Locked(db, 99)
    main._write_real_entry_row(c, "real_positions", ROW, sleep=lambda s: None)
    assert c.n == 98  # one try only once the time is used up


def test_a_row_the_reconcile_adopted_is_completed_and_keeps_its_stop(db):
    _old(db, "real_positions", ROW["opened_at"] - 20, sl="S0")
    assert main._write_real_entry_row(db, "real_positions", ROW) == (None, True)
    r = dict(db.execute("SELECT * FROM real_positions").fetchone())
    assert (r["strategy"], r["entry_order_id"], r["entry_price"], r["sl_order_id"]) == ("gap_and_go", "E1", 100.0, "S0")


def test_a_leftover_row_of_an_old_trade_is_replaced(db):
    _old(db, "real_positions", ROW["opened_at"] - 90_000, sl="OLD")
    assert main._write_real_entry_row(db, "real_positions", ROW) == (None, False)
    r = dict(db.execute("SELECT * FROM real_positions").fetchone())
    assert r["sl_order_id"] is None and r["opened_at"] == ROW["opened_at"]


FILL = {"ok": True, "qty": 10, "fill_price": 100.0, "order_id": "E1", "fill_price_confirmed": True}


def _long(db):
    with patch("kotak_live_feed.get_live_ticks", return_value={"ABC.NS": {"ltp": 100.0, "trading_symbol": "ABC-EQ"}}), \
         patch("main.get_scheduler_capital_inr", return_value=1e6), patch("main.get_runtime_setting", return_value=1e6), \
         patch("main._real_today_spent_inr", return_value=0.0), \
         patch("main._real_loss_budget", return_value={"real_pnl_today": 0.0, "ok": True, "detail": None}), \
         patch("main._is_strategy_viable_for_real_money", return_value=True):
        main._maybe_place_real_entry(db, "ABC.NS")


@pytest.fixture
def long_ready(db, monkeypatch):
    monkeypatch.setenv("REAL_TRADING_ENABLED", "YES")
    db.execute("INSERT INTO real_trading_control (id, enabled, updated_at, updated_by, reason) VALUES (1, 1, ?, 't', 't')",
               (time.time(),))
    db.execute("INSERT INTO signal_state (symbol, day, status, entry_price, stop_loss, initial_stop_loss, target, qty, entry_ts, "
               "fx_to_inr, interval) VALUES ('ABC.NS', 'd', 'long', 100, 95, 95, 130, 10, ?, 1.0, '5m')", (time.time(),))
    db.commit()
    return db


def test_long_entry_the_reconcile_adopted_first_gets_the_strategy_stop(long_ready):
    db = long_ready

    def fill(*a, **k):  # the reconcile runs while the entry waits for Kotak's fill price
        _old(db, "real_positions", time.time(), sl="DEFAULT")
        return FILL
    with patch("kotak_real_orders.place_real_entry", side_effect=fill), \
         patch("kotak_real_orders.cancel_real_order", return_value={"ok": True}) as cxl, \
         patch("kotak_real_orders.place_real_target", return_value={"ok": False}), \
         patch("kotak_real_orders.place_real_stop_loss", return_value={"ok": True, "order_id": "SL1", "trigger_price": 95.0}):
        _long(db)
    r = dict(db.execute("SELECT * FROM real_positions").fetchone())
    assert r["sl_order_id"] == "SL1" and r["entry_order_id"] == "E1" and cxl.call_args_list[0].args[0] == "DEFAULT"


def test_long_entry_keeps_the_default_stop_when_its_cancel_is_refused(long_ready):
    db = long_ready

    def fill(*a, **k):
        _old(db, "real_positions", time.time(), sl="DEFAULT")
        return FILL
    with patch("kotak_real_orders.place_real_entry", side_effect=fill), \
         patch("kotak_real_orders.cancel_real_order", return_value={"ok": False}), \
         patch("kotak_real_orders.place_real_stop_loss") as sl:
        _long(db)
    sl.assert_not_called()  # never two sell stops for one position
    assert db.execute("SELECT sl_order_id FROM real_positions").fetchone()[0] == "DEFAULT"


def test_a_failing_log_never_stops_the_stop(long_ready, monkeypatch):
    db = long_ready
    real = main._log_real_order_event

    def boom(conn, symbol, leg, event, *a, **k):
        if leg == "entry":
            raise sqlite3.OperationalError("database is locked")
        return real(conn, symbol, leg, event, *a, **k)
    monkeypatch.setattr(main, "_log_real_order_event", boom)
    with patch("kotak_real_orders.place_real_entry", return_value=FILL), \
         patch("kotak_real_orders.place_real_target", return_value={"ok": False}), \
         patch("kotak_real_orders.place_real_stop_loss", return_value={"ok": True, "order_id": "SL1", "trigger_price": 95.0}):
        _long(db)
    assert db.execute("SELECT sl_order_id FROM real_positions").fetchone()[0] == "SL1"


def test_long_entry_that_cannot_be_recorded_is_sold(long_ready, monkeypatch):
    monkeypatch.setattr(main, "_write_real_entry_row", lambda *a, **k: ("locked", False))
    with patch("kotak_real_orders.place_real_entry", return_value=FILL), \
         patch("kotak_real_orders.cancel_all_open_sells", return_value={"ok": True}), \
         patch("kotak_real_orders.place_real_stop_loss") as sl, \
         patch("kotak_real_orders.place_real_exit", return_value={"ok": True, "order_id": "X"}) as ex:
        _long(long_ready)
    assert ex.call_args.args[:2] == ("ABC-EQ", 10)
    sl.assert_not_called()
    ev = long_ready.execute("SELECT event, detail FROM real_order_events WHERE leg = 'exit'").fetchone()
    assert ev[0] == "confirmed" and "could not be recorded" in ev[1]


def test_swing_long_and_short_that_cannot_be_recorded_are_closed(db, monkeypatch):
    monkeypatch.setattr(main, "_write_real_entry_row", lambda *a, **k: ("locked", False))
    monkeypatch.setattr(main, "_ensure_resting_short_sl", lambda *a, **k: {"ok": True, "order_id": "S", "trigger_price": 105.0})
    with patch("kotak_real_orders.cancel_all_open_sells", return_value={"ok": True}), \
         patch("kotak_real_orders.cancel_all_open_buys", return_value={"ok": True}) as cxl, \
         patch("kotak_real_orders.place_real_exit", return_value={"ok": True}) as ex, \
         patch("kotak_real_orders.place_real_short_cover", return_value={"ok": True}) as cover:
        main._swing_long_entry_filled(db, "ABC.NS", "ABC-EQ", FILL, 95.0, "s", "r", "", 0.0)
        main._swing_short_entry_filled(db, "XYZ.NS", "XYZ-EQ", FILL, 105.0, "s", "r")
    assert ex.call_args.args[:2] == ("ABC-EQ", 10) and cover.call_args.args[:2] == ("XYZ-EQ", 10)
    assert cover.call_args.kwargs["product"] == main.SHORT_SWING_PRODUCT and cxl.called  # its resting stop goes first


def test_no_close_order_while_an_open_order_cannot_be_cancelled(db):
    with patch("kotak_real_orders.cancel_all_open_sells", return_value={"ok": False, "detail": "refused"}), \
         patch("kotak_real_orders.place_real_exit") as ex:
        assert main._unwind_unrecorded_equity_entry(db, "ABC.NS", "ABC-EQ", 10, "B", "MIS", "E1", "locked") is False
    ex.assert_not_called()
    assert "STILL OPEN" in db.execute("SELECT new_state FROM real_order_events WHERE leg = 'exit'").fetchone()[0]


def test_intraday_short_uses_the_same_write_and_unwind():
    import inspect
    src = inspect.getsource(main._maybe_place_real_short_entry)
    assert src.index("_write_real_entry_row") < src.index("_unwind_unrecorded_equity_entry") < src.index("place_real_short_stop_loss")
    assert "INSERT INTO real_positions_short" not in src
