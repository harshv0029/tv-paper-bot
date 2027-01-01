"""B-2332 (CUPID 1-Jan-2027): an open real short is looked at on every tick like a long, and a cover that could not be done is
tried again until it is, without booking the paper loss again each time."""
import inspect
import time

import pytest

import main


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    monkeypatch.setattr(main, "_real_swing_exit_session_open", lambda: True)
    c = main.get_db()
    c.execute("INSERT INTO real_positions_short (symbol, kotak_trading_symbol, qty, entry_price, entry_order_id, opened_at, day) "
              "VALUES ('ABC.NS', 'ABC-EQ', 4, 184.33, '1', ?, ?)", (time.time() - 3600, main.ist_now().strftime("%Y-%m-%d")))
    c.commit()
    yield c
    c.close()


def _event(c, event, age, leg="short_cover"):
    c.execute("INSERT INTO real_order_events (ts, symbol, leg, event, detail) VALUES (?, 'ABC.NS', ?, ?, 'reason: stop hit; x')",
              (time.time() - age, leg, event))
    c.commit()


def test_open_real_shorts_are_in_every_tick(db):
    assert main._open_real_short_symbols(db) == {"ABC.NS"}
    src = inspect.getsource(main._scheduler_tick)
    assert "| _open_real_short_symbols(conn)" in src and "open_equity_symbols | open_real_symbols |" in src


@pytest.mark.parametrize("event,owed", [("failed", True), ("cover_deferred", True), ("confirmed", False), (None, False)])
def test_owed_cover_replaces_the_paper_engine(db, monkeypatch, event, owed):
    ran = []
    monkeypatch.setattr(main, "_maybe_sync_real_stop_loss_short", lambda c, s: ran.append(s))
    if event:
        _event(db, event, 5)  # also within the retry interval: the paper engine must not close the same short again
    assert main._retry_owed_short_cover(db, "ABC.NS") is owed
    assert ran == (["ABC.NS"] if owed else [])
    assert main._retry_owed_short_cover(db, "XYZ.NS") is False


def test_outside_the_session_the_engine_runs_as_before(db, monkeypatch):
    _event(db, "failed", 5)
    monkeypatch.setattr(main, "_real_swing_exit_session_open", lambda: False)
    monkeypatch.setattr(main, "_maybe_sync_real_stop_loss_short", lambda *a: pytest.fail("no retry when closed"))
    assert main._retry_owed_short_cover(db, "ABC.NS") is False


@pytest.mark.parametrize("owed", [True, False])
def test_scan_skips_the_paper_short_engine_while_a_cover_is_owed(db, monkeypatch, owed):
    calls = []
    cfg = next(c for c in main.WATCHLIST if c["symbol"].endswith(".NS"))
    monkeypatch.setattr(main, "_auto_signal_core", lambda **k: {"action_taken": "no_signal"})
    monkeypatch.setattr(main, "_short_signal_core", lambda **k: calls.append("core") or {"action_taken": "exited_short_stop_hit"})
    monkeypatch.setattr(main, "_retry_owed_short_cover", lambda c, s: owed)
    monkeypatch.setattr(main, "_maybe_place_real_short_exit", lambda c, s, reason=None: calls.append("exit"))
    monkeypatch.setattr(main, "_maybe_sync_real_stop_loss", lambda *a: None)
    monkeypatch.setattr(main, "_scan_only_intraday_cells", lambda *a: None)
    main._scan_equity_symbol_sync(cfg["symbol"], cfg, 10000.0, 2.0, 2.0, 180)
    assert calls == ([] if owed else ["core", "exit"])
