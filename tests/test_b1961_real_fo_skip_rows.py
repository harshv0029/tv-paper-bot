"""B-1961: skipped_* real_fo_trades rows are capped and de-duplicated (Upstash daily budget)."""
import sqlite3

import main


def _conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE real_fo_trades (id INTEGER PRIMARY KEY, ts REAL, day TEXT, leg_key TEXT, "
              "kotak_trading_symbol TEXT, side TEXT, qty INTEGER, price_est REAL, notional_inr REAL, status TEXT, "
              "order_id TEXT, detail TEXT, raw_response TEXT)")
    return c


def _rows(c):
    return [dict(r) for r in c.execute("SELECT status, detail FROM real_fo_trades ORDER BY id")]


def test_identical_skip_written_once_per_window(monkeypatch):
    c = _conn()
    t = [1000.0]
    monkeypatch.setattr(main.time, "time", lambda: t[0])
    for _ in range(3):
        main._log_real_fo_attempt(c, "L1", "B", "skipped_no_liquid_strike", detail="x")
    assert len(_rows(c)) == 1
    main._log_real_fo_attempt(c, "L1", "B", "skipped_no_liquid_strike", detail="y")  # changed text: written
    main._log_real_fo_attempt(c, "L2", "B", "skipped_no_liquid_strike", detail="x")  # other leg: written
    assert len(_rows(c)) == 3
    t[0] += main._REAL_FO_SKIP_DEDUP_S + 1
    main._log_real_fo_attempt(c, "L1", "B", "skipped_no_liquid_strike", detail="x")  # window passed: written
    assert len(_rows(c)) == 4


def test_placed_rows_never_deduped_or_cut(monkeypatch):
    c = _conn()
    monkeypatch.setattr(main, "_mirror_fo_attempt_to_order_log", lambda *a, **k: None)
    long = "reason: r; " + "z" * 3000
    for _ in range(2):
        main._log_real_fo_attempt(c, "L1", "B", "confirmed", detail=long)
    rows = _rows(c)
    assert len(rows) == 2 and all(r["detail"] == long for r in rows)


def test_long_skip_detail_keeps_head_and_tail():
    c = _conn()
    d = "HEAD" + "m" * 5000 + "TAIL"
    main._log_real_fo_attempt(c, "L1", "B", "skipped_no_liquid_strike", detail=d)
    got = _rows(c)[0]["detail"]
    assert got.startswith("HEAD") and got.endswith("TAIL") and "chars cut" in got
    assert len(got) < main._REAL_FO_SKIP_DETAIL_MAX + 40
