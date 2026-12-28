"""B-2239: one held database lock must not end the paper passes that come after it, and nothing is entered twice."""
import datetime as dt
import sqlite3
from contextlib import closing

import pytest

import main

NOW = dt.datetime(2026, 12, 28, 12, 59)


@pytest.fixture
def db(monkeypatch, tmp_path):
    path = str(tmp_path / "l.db")
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()

    def short_wait():
        c = sqlite3.connect(path, timeout=0.05)
        c.row_factory = sqlite3.Row
        return c
    monkeypatch.setattr(main, "get_db", short_wait)
    return path


def _paper(conn, tag):
    conn.execute("INSERT INTO fno_momo_paper_trades (tag, day, status, contract, underlying, option_type, opened_ts, entry_price, "
                 "peak_price, stop_price) VALUES (?, '2026-12-28', 'open', 'C', 'NIFTY', 'CE', 1, 10, 10, 9)", (tag,))


def _run(monkeypatch, step, variants):
    """The real tick hook with only the parts that need a market or a network replaced."""
    monkeypatch.setattr(main, "FNO_MOMO_VARIANTS", [{"tag": t, "gate": t} for t in variants])
    monkeypatch.setattr(main, "_fno_momo_step", step)
    monkeypatch.setattr(main, "_fno_momo_table_ready", lambda: True)
    monkeypatch.setattr(main, "_fno_momo_due", lambda *a: True)
    monkeypatch.setattr(main, "ist_now", lambda: NOW)
    monkeypatch.setattr(main, "_fno_by_index_snapshot", lambda: {"ok": True, "cached": True, "groups": {}})
    for f in ("_fno_opt_viab_restore_tick", "_fno_momo_eod_sweep", "_fno_v6_real_sweep", "_fno_held_quotes_warm", "_idxopt_tick",
              "_fno_ml_tick", "_fno_fut_tick", "_scan_sla_record", "_nifty_commentary_maybe_save", "_tg_tick"):
        monkeypatch.setattr(main, f, lambda *a, **k: None)
    main._fno_momo_tick_hook()


def test_only_the_pass_that_met_the_lock_fails(db, monkeypatch):
    holder = sqlite3.connect(db)
    holder.execute("INSERT INTO fno_momo_scan_log (tag, day, ts, entered) VALUES ('h', 'd', 1, 0)")  # holds the write lock
    errors, tries = [], []
    monkeypatch.setattr(main, "_remark_error", lambda tag, *a, **k: errors.append(tag))

    def step(conn, snapshot=None, variant=None, quote=None):
        tag = variant["tag"]
        tries.append(tag)
        if conn.execute("SELECT 1 FROM fno_momo_paper_trades WHERE tag = ?", (tag,)).fetchone():
            return
        if tag == "reads_only":
            holder.commit()  # the lock is free from here on
            return
        _paper(conn, tag)
        conn.commit()
    _run(monkeypatch, step, ["a", "reads_only", "b", "c"])
    assert errors == ["a"] and tries == ["a", "reads_only", "b", "c"]
    _run(monkeypatch, step, ["a", "b", "c"])  # the next tick, 30 s later
    with closing(sqlite3.connect(db)) as c:
        got = c.execute("SELECT tag, COUNT(*) FROM fno_momo_paper_trades GROUP BY tag ORDER BY tag").fetchall()
    assert got == [("a", 1), ("b", 1), ("c", 1)] and errors == ["a"]


def test_rows_already_written_are_kept_and_other_errors_are_left_alone(db):
    with closing(main.get_db()) as c:
        _paper(c, "x")
        assert main._fno_paper_end_locked_txn(c, ValueError("database is locked")) is False and c.in_transaction
        assert main._fno_paper_end_locked_txn(c, sqlite3.OperationalError("no such table: x")) is False and c.in_transaction
        assert main._fno_paper_end_locked_txn(c, sqlite3.OperationalError("database is locked")) is True and not c.in_transaction
    with closing(main.get_db()) as c:
        assert c.execute("SELECT COUNT(*) FROM fno_momo_paper_trades").fetchone()[0] == 1


@pytest.mark.parametrize("tick,inner,ready", [("_idxopt_tick", "_idxopt_step", None), ("_fno_ml_tick", "_fno_ml_step", "_fno_ml_table_ready"),
                                              ("_fno_fut_tick", "_fno_fut_step", "_fno_fut_table_ready")])
def test_the_other_paper_engines_leave_a_clean_connection(db, monkeypatch, tick, inner, ready):
    monkeypatch.setattr(main, "ist_now", lambda: NOW)
    monkeypatch.setattr(main, "_nse_regular_trading_day", lambda *a: True)
    monkeypatch.setattr(main, "_idxopt_sample_futvol", lambda *a: None)
    if ready:
        monkeypatch.setattr(main, ready, lambda: True)
    monkeypatch.setattr(main, inner, lambda conn, *a, **k: _paper(conn, "z"))
    holder = sqlite3.connect(db)
    holder.execute("INSERT INTO fno_momo_scan_log (tag, day, ts, entered) VALUES ('h', 'd', 1, 0)")
    with closing(main.get_db()) as c:
        getattr(main, tick)(c)
        assert not c.in_transaction
    holder.rollback()


def test_a_remark_save_that_met_the_lock_is_saved_once_on_the_next_try(db, monkeypatch):
    srm = main._srm
    monkeypatch.setattr(srm, "_PENDING", {})
    monkeypatch.setattr(srm, "_SYMBOLS", {})
    monkeypatch.setattr(srm, "STATE", dict(srm.STATE, last_flush_ts=None))
    holder = sqlite3.connect(db)
    holder.execute("INSERT INTO fno_momo_scan_log (tag, day, ts, entered) VALUES ('h', 'd', 1, 0)")
    srm.note("2026-12-28", "t", "view6", "skipped_x", n=3)
    assert srm.flush(main.get_db, "2026-12-28", "2026-11-28") == 0 and srm.STATE["last_flush_ts"] is None  # due again in 60 s
    holder.commit()
    assert srm.flush(main.get_db, "2026-12-28", "2026-11-28") == 1
    assert srm.flush(main.get_db, "2026-12-28", "2026-11-28") == 0
    with closing(main.get_db()) as c:
        assert c.execute("SELECT count FROM strategy_remarks WHERE tag = 't'").fetchone()[0] == 3
