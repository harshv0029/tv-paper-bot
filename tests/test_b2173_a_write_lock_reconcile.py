"""B-2091 leftovers: the 5-min reconcile, the swing stop alignment and the kill switch never call Kotak, Upstash or a bar
download while their own write holds the database."""
import sqlite3
from unittest.mock import patch

import pandas as pd
import pytest

import main


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "l.db"))
    main.init_db()
    c = main.get_db()
    yield c
    c.close()


def _free() -> bool:
    c = sqlite3.connect(main.DB_PATH, timeout=0)
    try:
        c.execute("BEGIN IMMEDIATE")
        c.rollback()
        return True
    except sqlite3.OperationalError:
        return False
    finally:
        c.close()


@pytest.mark.parametrize("swing", [False, True])
def test_adoption_is_committed_before_the_next_outside_call(db, monkeypatch, swing):
    import kotak_real_orders as kro
    seen = []
    pos = {"exSeg": "nse_cm", "trdSym": "ABC-EQ", "flBuyQty": 5, "flSellQty": 0, "buyAmt": 500.0, "sellAmt": 0,
           "prod": "CNC" if swing else "MIS"}
    if swing:
        db.execute("INSERT INTO signal_state_swing (symbol, strategy, entry_day, entry_price, initial_stop_loss, qty, entry_ts, fx_to_inr) "
                   "VALUES ('ABC.NS', 't', '2026-12-22', 100, 95, 5, 1, 1.0)")
        db.commit()
    for m in ("place_real_stop_loss", "ensure_resting_sl", "place_real_target"):
        monkeypatch.setattr(kro, m, lambda *a, **k: seen.append(_free()) or {"ok": False, "detail": "t"})
    monkeypatch.setattr(main, "_ensure_signal_state_for_real_position", lambda *a: seen.append(_free()) or False)
    monkeypatch.setattr(main, "_sync_real_positions_swing_external", lambda c: seen.append(_free()))
    with patch("kotak_neo.positions", return_value={"data": [pos]}), patch("kotak_neo.holdings", return_value={"data": []}), \
         patch("kotak_neo.limits", return_value={"Net": "1000"}), patch("kotak_neo.order_report", return_value={"data": []}), \
         patch("kotak_neo.login", side_effect=RuntimeError("test")):
        r = main._reconcile_real_positions_core(adopt="*")
    assert len(r["adopted"]) == 1 and seen and all(seen)


def test_swing_stop_alignment_reads_quotes_with_the_lock_free(db, monkeypatch):
    seen = []
    for i in (1, 2):
        db.execute("INSERT INTO real_positions_swing (symbol, kotak_trading_symbol, qty, entry_price, opened_at, day, stop_loss) "
                   "VALUES (?, ?, 1, 100, 1, 'd', 95)", (f"S{i}.NS", f"S{i}-EQ"))
    db.commit()
    monkeypatch.setattr(main, "_swing_entry_day_floor_for_row", lambda c, r: 95.0)
    monkeypatch.setattr(main, "_entry_floor_can_rest", lambda *a: seen.append(_free()) or True)
    monkeypatch.setattr(main, "_sync_real_positions_swing_external", lambda c: None)
    book = [{"trdSym": f"S{i}-EQ", "trnsTp": "S", "prcTp": "SL", "ordSt": "trigger pending", "trgPrc": "90", "nOrdNo": str(i)} for i in (1, 2)]
    assert len(main._align_swing_sl_rows_to_kotak(db, book)) == 2 and seen == [True, True]


def test_kill_switch_downloads_bars_with_the_lock_free(db, monkeypatch):
    seen = []
    for i in (1, 2):
        db.execute("INSERT INTO signal_state (symbol, status, day, entry_price, stop_loss, target, qty, entry_ts, fx_to_inr, interval) "
                   "VALUES (?, 'long', 'd', 100, 95, 110, 1, 1, 1.0, '5m')", (f"P{i}.NS",))
    db.commit()
    monkeypatch.setattr(main, "fetch_ohlc", lambda *a, **k: seen.append(_free()) or pd.DataFrame({"Close": [101.0]}))
    main._force_close_all_positions(db, "t")
    assert seen == [True, True] and db.execute("SELECT COUNT(*) FROM trades WHERE action = 'sell'").fetchone()[0] == 2
