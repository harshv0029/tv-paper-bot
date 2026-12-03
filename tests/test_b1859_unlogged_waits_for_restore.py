"""B-1859 (daily review 2026-12-03): the UNLOGGED sweep must not run before the order log's git restore, or it tags
the bot's own pre-boot orders (22 false alarms at 13:08 IST after the 13:07 boot). It still runs if the restore stays
unreachable past _GIT_TIER_UNHYDRATED_PUSH_AFTER_S."""
import os
import tempfile
import time
from contextlib import closing

import pytest

import main

ROW = {"nOrdNo": "<id>1", "ordDtTm": "03-Dec-2026 09:15:16", "trdSym": "ABCAPITAL-EQ", "trnsTp": "S", "prcTp": "SL",
       "qty": 1, "trgPrc": 373.25, "ordSt": "trigger pending"}


@pytest.fixture
def conn(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "_flush_pending_kotak_sends", lambda c, min_age=0: None)
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda only=None: 0)
    with closing(main.get_db()) as c:
        yield c


def _unlogged(c):
    return c.execute("SELECT COUNT(*) FROM real_order_events WHERE event='kotak_order_not_in_app_log'").fetchone()[0]


def test_sweep_waits_while_order_log_not_restored(conn, monkeypatch):
    monkeypatch.setattr(main, "_git_tier_hydrated", set())
    monkeypatch.setattr(main, "_git_tier_unhydrated_since", {"real_order_events": time.time() - 60})
    assert main._log_unlogged_kotak_orders(conn, [ROW]) == 0 and _unlogged(conn) == 0


def test_sweep_runs_once_restored(conn, monkeypatch):
    monkeypatch.setattr(main, "_git_tier_hydrated", {"real_order_events"})
    main._log_unlogged_kotak_orders(conn, [ROW])
    assert _unlogged(conn) == 1


def test_sweep_runs_if_restore_stays_unreachable(conn, monkeypatch):
    monkeypatch.setattr(main, "_git_tier_hydrated", set())
    monkeypatch.setattr(main, "_git_tier_unhydrated_since",
                        {"real_order_events": time.time() - main._GIT_TIER_UNHYDRATED_PUSH_AFTER_S - 1})
    main._log_unlogged_kotak_orders(conn, [ROW])
    assert _unlogged(conn) == 1
