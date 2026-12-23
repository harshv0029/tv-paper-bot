"""B-2091 / B-1716: paper, log and observability writers never hold the SQLite write lock across a network call (the
default timeout is 30 s, so a hold longer than that is a 'database is locked' error in whoever else writes)."""
import datetime as dt
import json
import sqlite3
import time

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
    """True when another connection can take the write lock right now."""
    c = sqlite3.connect(main.DB_PATH, timeout=0)
    try:
        c.execute("BEGIN IMMEDIATE")
        c.rollback()
        return True
    except sqlite3.OperationalError:
        return False
    finally:
        c.close()


def test_news_log_frees_the_lock_before_each_news_fetch(db, monkeypatch):
    seen = []
    monkeypatch.setattr(main.news_signals, "entry_verdict", lambda *a, **k: seen.append(_free()) or {"action": "allow", "stock": {}})
    monkeypatch.setattr(main, "_news_live_ltp", lambda *a, **k: 0.0)
    cands = [(f"S{i}.NS", "long", "entry", "t", 0, None) for i in range(4)]
    assert main._news_monitor_log(db, cands, "2026-12-22", time.time(), ms={"market": {}, "sectors": {}}) == 4
    assert seen == [True] * 4
    assert db.execute("SELECT COUNT(*) FROM news_signal_events").fetchone()[0] == 4


def test_fo_chain_snapshot_frees_the_lock_before_each_quote(db, monkeypatch):
    import pandas as pd

    import nse_fo_chain
    seen = []
    c = {"strike": 1, "expiry": "2026-12-31", "dte": 9, "premium": 1.0, "lot_size": 1, "kotak_trading_symbol": "X"}
    monkeypatch.setattr(main, "_fo_monitor_last_snapshot_ts", 0.0)
    monkeypatch.setattr(main, "fetch_ohlc", lambda *a, **k: seen.append(_free()) or pd.DataFrame({"Close": [100.0]}))
    monkeypatch.setattr(nse_fo_chain, "select_nse_future", lambda *a, **k: seen.append(_free()) or (c, None))
    monkeypatch.setattr(nse_fo_chain, "select_nse_option_contract_by_expiry_class",
                        lambda *a, **k: seen.append(_free()) or (c, None))
    main._fo_chain_monitoring_snapshot(db)
    assert len(seen) == 6 * len(main.FO_MONITORED_UNDERLYINGS) and all(seen)
    assert db.execute("SELECT COUNT(*) FROM fo_chain_snapshot").fetchone()[0] == 5 * len(main.FO_MONITORED_UNDERLYINGS)


@pytest.mark.parametrize("adv,table,mod", [("_mcx_ip_advance", "_MCX_IP_TABLE", "_mcx_ip"),
                                           ("_idx_ip_advance", "_IDX_IP_TABLE", "_idx_ip")])
def test_paper_twin_update_is_committed_before_the_next_cell(db, monkeypatch, adv, table, mod):
    import pandas as pd
    df = pd.DataFrame({"Open": [1.0], "High": [1.0], "Low": [1.0], "Close": [1.0]}, index=[pd.Timestamp("2026-12-22 10:00")])
    monkeypatch.setattr(getattr(main, mod), "step_bar", lambda *a, **k: (None, None))
    row = {"state_json": json.dumps({"stop": 0.9, "e": 1.0}), "last_bar_ts": "2026-12-22 09:00", "id": 1}
    args = (db, {"dir": "long", "tag": "t", "symbol": "X"}, row, df, None, time.time()) + ((930,) if mod == "_idx_ip" else ())
    db.execute("SELECT 1")
    assert getattr(main, adv)(*args) is False
    assert not db.in_transaction and _free()


def test_news_variants_free_the_lock_between_entry_checks(db, monkeypatch):
    seen = []
    ok = {"actionable": True, "confident": True, "publishers": ["a", "b"], "event": "e", "headline": "h"}
    monkeypatch.setattr(main.news_signals, "confirmation", lambda *a, **k: ok)
    monkeypatch.setattr(main, "_news_var_entry_ok", lambda *a, **k: seen.append(_free()) or True)
    main._news_variants_step(db, "AAA.NS", {"score": 0.5}, time.time(), 100.0)
    assert len(seen) == len(main.NEWS_VARIANTS) and all(seen)
    assert dt.date.today()
