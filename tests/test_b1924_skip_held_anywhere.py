"""B-1924: a stock held in ANY real equity table gets no new real entry from another engine (B-1921 on hold)."""
import sqlite3

import main


def _db():
    c = sqlite3.connect(":memory:")
    for t in main._EQUITY_REAL_TABLES:
        c.execute(f"CREATE TABLE {t} (symbol TEXT PRIMARY KEY)")
    return c


def test_held_anywhere_each_table():
    c = _db()
    assert main._symbol_held_anywhere(c, "MEESHO") is None
    for t in main._EQUITY_REAL_TABLES:
        c.execute(f"INSERT INTO {t} VALUES ('X_{t}')")
        assert main._symbol_held_anywhere(c, f"X_{t}") == t


def test_every_equity_entry_uses_the_cross_table_check():
    src = open(main.__file__).read()
    assert src.count("_held_in = _symbol_held_for_product(conn, symbol, _kotak_trdsym_for(symbol), ") == 3  # B-2026
    for single in ('SELECT 1 FROM real_positions WHERE symbol = ?", (symbol,)).fetchone():\n        _log_real_attempt(conn, symbol, "B", "skipped_already_open")',
                   'SELECT 1 FROM real_positions_swing WHERE symbol = ?", (symbol,)).fetchone():\n        _log_real_attempt(conn, symbol, "B", "skipped_already_open"'):
        assert single not in src
