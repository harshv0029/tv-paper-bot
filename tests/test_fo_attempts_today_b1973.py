"""B-1973: /fo-entry-diagnosis lists today's option attempts; a buy/short outside the F&O list logs why no CE/PE."""
import os
import tempfile
from contextlib import closing
from unittest.mock import patch

import main


def _fresh_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    main.DB_PATH = path
    main.init_db()
    main._real_fo_skip_last.clear()


def _ins(conn, ts, leg, status, detail, day):
    conn.execute("INSERT INTO real_fo_trades (ts, day, leg_key, side, status, detail) VALUES (?, ?, ?, 'B', ?, ?)",
                 (ts, day, leg, status, detail))


def test_attempts_today_newest_first_masks_rupees_and_drops_noise():
    _fresh_db()
    day = "2026-12-14"
    with closing(main.get_db()) as conn:
        _ins(conn, 1797221000.0, "IREDA:PUT", "skipped_no_contract", "no strike fits; available = Rs15,063.50", day)
        _ins(conn, 1797222000.0, "TCS:CALL", "skipped_option_swing_not_allowed", "x", day)
        _ins(conn, 1797223000.0, "SBIN:CALL", "skipped_money", "Rs 900", day)
        _ins(conn, 1797223000.0, "OLD:PUT", "skipped_money", "y", "2026-12-13")
        conn.commit()
    rows = main._fo_attempts_today(day)
    assert [r["leg"] for r in rows] == ["SBIN:CALL", "IREDA:PUT"]
    assert "15,063" not in rows[1]["detail"] and "Rs<amt>" in rows[1]["detail"]
    assert rows[1]["time_ist"] == "09:33:20"


def test_attempts_today_never_raises():
    with patch.object(main, "get_db", side_effect=RuntimeError("boom")):
        assert "error" in main._fo_attempts_today("2026-12-14")[0]


def _status_rows():
    with closing(main.get_db()) as conn:
        return [(r["leg_key"], r["status"]) for r in conn.execute("SELECT leg_key, status FROM real_fo_trades")]


def test_short_on_non_fo_stock_logs_skip():
    _fresh_db()
    with patch.object(main, "is_real_fo_trading_enabled", return_value=True), \
         patch.object(main, "_swing_real_entry_session_open", return_value=True):
        with closing(main.get_db()) as conn:
            main._maybe_place_short_option_leg(conn, "EXIDEIND.NS", "tag_x")
            main._maybe_place_buy_option_leg(conn, "TATACOMM.NS", "tag_y")
            main._maybe_place_equity_option_leg(conn, "ZZZNOTFO.NS", "tag_z", "call")  # swing owner: no log
    assert sorted(_status_rows()) == [("EXIDEIND:PUT", "skipped_not_fo_stock"), ("TATACOMM:CALL", "skipped_not_fo_stock")]


def test_non_fo_skip_not_logged_when_session_closed():
    _fresh_db()
    with patch.object(main, "is_real_fo_trading_enabled", return_value=True), \
         patch.object(main, "_swing_real_entry_session_open", return_value=False):
        with closing(main.get_db()) as conn:
            main._maybe_place_short_option_leg(conn, "EXIDEIND.NS", "tag_x")
    assert _status_rows() == []


def test_attempts_split_stock_legs_and_view6_legs_b1974():
    """B-1974: View 6 index rows get their own 60-row list and never push the stock option legs out."""
    _fresh_db()
    day = "2026-12-14"
    v6 = main.FNO_V6_REAL_LEG_PREFIX
    with closing(main.get_db()) as conn:
        _ins(conn, 1797221000.0, "IREDA:PUT", "skipped_no_contract", "x", day)
        for i in range(main.FO_ATTEMPTS_TODAY_MAX + 5):
            _ins(conn, 1797222000.0 + i, f"{v6}BANKNIFTY {i} PE", "skipped_not_option_pool", "y", day)
        conn.commit()
    stock = main._fo_attempts_today(day)
    index = main._fo_attempts_today(day, v6=True)
    assert [r["leg"] for r in stock] == ["IREDA:PUT"]
    assert len(index) == main.FO_ATTEMPTS_TODAY_MAX
    assert all(r["leg"].startswith(v6) for r in index)


def test_setup_scan_rows_go_to_view6_list_b1974():
    """B-1974 gap: index per-strike setup scans log '<CONTRACT>:SETUP' (no V6: prefix); they must not fill the
    stock list."""
    _fresh_db()
    day = "2026-12-14"
    with closing(main.get_db()) as conn:
        _ins(conn, 1797221000.0, "IREDA:PUT", "skipped_no_contract", "x", day)
        for i in range(main.FO_ATTEMPTS_TODAY_MAX + 3):
            _ins(conn, 1797222000.0 + i, f"NIFTY25DEC{i}CE:SETUP", "skipped_not_option_pool", "y", day)
        conn.commit()
    assert [r["leg"] for r in main._fo_attempts_today(day)] == ["IREDA:PUT"]
    v6 = main._fo_attempts_today(day, v6=True)
    assert len(v6) == main.FO_ATTEMPTS_TODAY_MAX and all(r["leg"].endswith(":SETUP") for r in v6)
