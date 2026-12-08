"""B-1916 (user 2026-12-08): View 4 showed ZYDUSLIFE "SL trailed" Rs1174 -> Rs1174 53 times with nothing at Kotak.
An adopted small step that leaves the live stop unchanged logs no order event; a real move still logs 'trailed'."""
import sys
import time
import types
from contextlib import closing

import pytest

import main


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"), raising=False)
    main.init_db()
    monkeypatch.setattr(main, "_sync_real_positions_swing_external", lambda c: None)
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO signal_state_swing (symbol, strategy, entry_day, entry_price, initial_stop_loss, qty, "
                  "entry_ts) VALUES ('ZYDUSLIFE.NS', 'tag', '2026-12-01', 1200.0, 1150.0, 1, ?)", (time.time(),))
        c.execute("INSERT INTO real_positions_swing (symbol, kotak_trading_symbol, qty, entry_price, opened_at, day, "
                  "stop_loss, sl_order_id, sl_trigger_price, strategy) VALUES ('ZYDUSLIFE.NS','ZYDUSLIFE-EQ',1,1200.0,"
                  "0,'2026-12-01',1174.0,'OID',1174.0,'tag')")
        c.commit()
    monkeypatch.setattr(main, "_swing_long_trail_rule", lambda *a, **k: None)
    monkeypatch.setattr(main, "_swing_strategy_stop_level", lambda *a, **k: 1174.4)
    monkeypatch.setattr(main, "_swing_trail_peak_get", lambda *a, **k: None)


def _events():
    with closing(main.get_db()) as c:
        return [tuple(r) for r in c.execute("SELECT event, new_state FROM real_order_events WHERE leg = 'sl'")]


def _kro(monkeypatch, res):
    monkeypatch.setitem(sys.modules, "kotak_real_orders", types.SimpleNamespace(ensure_resting_sl=lambda *a, **k: res))


def test_unchanged_small_step_adopt_logs_nothing(db, monkeypatch):
    _kro(monkeypatch, {"ok": True, "action": "adopted_small_step", "order_id": "OID", "trigger_price": 1174.0})
    with closing(main.get_db()) as c:
        acts = main._sync_swing_resting_sl_to_strategy(c)
    assert acts and acts[0].get("unchanged") and _events() == []


def test_real_move_still_logs_trailed(db, monkeypatch):
    _kro(monkeypatch, {"ok": True, "action": "placed", "order_id": "NEW", "trigger_price": 1174.4})
    with closing(main.get_db()) as c:
        main._sync_swing_resting_sl_to_strategy(c)
    assert _events() == [("trailed", "resting SELL trigger Rs1174.40")]
