"""B-2069 (user 2026-12-21 "Keep it 50"): one sector may hold up to 50% of the account (was 25%)."""
import sqlite3

import main


def _conn():
    conn = sqlite3.connect(":memory:"); conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE real_positions_swing (symbol TEXT, qty REAL, entry_price REAL)")
    return conn


def test_cap_is_50_pct():
    assert main.SECTOR_EXPOSURE_CAP_PCT == 50.0


def test_40_pct_sector_now_allowed_60_pct_blocked(monkeypatch):
    conn = _conn()
    monkeypatch.setattr(main, "_sector_of_symbol", lambda: {"X.NS": "Bank"})
    monkeypatch.setattr(main, "get_scheduler_capital_inr", lambda: 100000.0)
    assert main._sector_cap_blocks(conn, "X.NS", 40, 1000.0) is None      # Rs40k = 40% (blocked at the old 25%)
    r = main._sector_cap_blocks(conn, "X.NS", 60, 1000.0)                  # Rs60k = 60% > 50%
    assert r and "50% of account" in r


def test_open_same_sector_counts_toward_cap(monkeypatch):
    conn = _conn()
    conn.execute("INSERT INTO real_positions_swing VALUES ('Y.NS', 30, 1000.0)")  # Rs30k open, free Net Rs70k
    monkeypatch.setattr(main, "_sector_of_symbol", lambda: {"X.NS": "Bank", "Y.NS": "Bank"})
    monkeypatch.setattr(main, "get_scheduler_capital_inr", lambda: 70000.0)
    assert main._sector_cap_blocks(conn, "X.NS", 20, 1000.0) is None      # 30k + 20k = 50k = cap, allowed
    assert main._sector_cap_blocks(conn, "X.NS", 21, 1000.0)              # 51k > 50k
