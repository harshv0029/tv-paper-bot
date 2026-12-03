"""B-1857 (user 2026-12-03): View 6 table of today's REAL-money single-leg trades (live + closed) with strategy name."""
import os
import tempfile
import time
from contextlib import closing

import pytest

import main


@pytest.fixture
def conn(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    with closing(main.get_db()) as c:
        yield c


def _buy(c, ts, leg, sym, name):
    c.execute("INSERT INTO real_fo_trades (ts, day, leg_key, kotak_trading_symbol, side, qty, price_est, status, detail) "
              "VALUES (?, ?, ?, ?, 'B', 20, 154.55, 'confirmed', ?)",
              (ts, main.ist_now().strftime("%Y-%m-%d"), leg, sym, f"View 6 {name} paper entry mirrored (x); trail 5%"))


def test_closed_and_open_rows(conn):
    now = time.time()
    _buy(conn, now - 600, "V6:SENSEX 83100 PE 03-Dec-2026", "SENSEX26D0383100PE", "30_SINGLE_tagA")
    conn.execute("INSERT INTO real_fo_trades (ts, day, leg_key, kotak_trading_symbol, side, status) VALUES "
                 "(?, ?, 'V6:SENSEX 83100 PE 03-Dec-2026', 'SENSEX26D0383100PE', 'S', 'closed_per_kotak')",
                 (now - 500, main.ist_now().strftime("%Y-%m-%d")))
    _buy(conn, now - 100, "V6:NIFTY 24000 CE 09-Dec-2026", "NIFTY24000CE", "31_SINGLE_tagB")
    conn.execute("INSERT INTO real_fo_positions (leg_key, underlying, strategy_tag, kotak_trading_symbol, instrument_token, "
                 "exchange_segment, qty, entry_price, opened_at, day, sl_trigger_price, peak_price, trail_dist) VALUES "
                 "('V6:NIFTY 24000 CE 09-Dec-2026', 'NIFTY', 'single_leg_v6:tagB', 'NIFTY24000CE', '77', 'nse_fo', 75, 100, ?, ?, 95, 104, 5)",
                 (now - 99, main.ist_now().strftime("%Y-%m-%d")))
    # paper-only / non-V6 entries never appear
    conn.execute("INSERT INTO real_fo_trades (ts, day, leg_key, side, status) VALUES (?, ?, 'X:OTHER', 'B', 'confirmed')",
                 (now, main.ist_now().strftime("%Y-%m-%d")))
    conn.commit()
    kt = [{"symbol": "SENSEX26D0383100PE", "exit_time_utc": now - 520, "entry_price_native": 155.15,
           "exit_price_native": 152.2, "qty": 20, "pnl_inr": -59.0}]
    rows = main._fno_v6_real_today_rows(conn, kt, lambda tok: 106.0 if tok == "77" else None)
    assert [r["status"] for r in rows] == ["open", "closed"]
    op, cl = rows
    assert op["strategy_name"] == "31_SINGLE_tagB" and op["last"] == 106.0 and op["pnl_inr"] == 450.0
    assert op["net_pct"] == round(6.0 - main.ROUND_TRIP_COST_PCT, 2) and op["sl"] == 95
    assert cl["strategy_name"] == "30_SINGLE_tagA" and (cl["entry"], cl["exit"], cl["pnl_inr"]) == (155.15, 152.2, -59.0)
    assert cl["close_reason"] == "SL hit / closed at Kotak" and cl["closed_ist"]
    assert cl["net_pct"] == round(round((152.2 - 155.15) / 155.15 * 100, 2) - main.ROUND_TRIP_COST_PCT, 2)


def test_endpoint_and_page(conn, monkeypatch):
    monkeypatch.setattr(main, "get_real_trades_today_list", lambda: None)
    from fastapi.testclient import TestClient
    r = TestClient(main.app).get("/fno-v6-real-today")
    assert r.status_code == 200 and r.json()["rows"] == [] and r.json()["kotak_trades_known"] is False
    h = open(os.path.join(os.path.dirname(main.__file__), "static", "trade-view6.html"), encoding="utf-8").read()
    assert 'id="rtrades"' in h and "Strategy name" in h and "/fno-v6-real-today" in h and "loadReal" in h


def test_view7_table_and_scope(conn, monkeypatch):
    # user 2026-12-03 "Also on view 7": same table on View 7, scoped to V7: legs (View 7 is paper only -> empty)
    _buy(conn, time.time(), "V6:SENSEX 83100 PE 03-Dec-2026", "SENSEX26D0383100PE", "30_SINGLE_tagA")
    conn.commit()
    monkeypatch.setattr(main, "get_real_trades_today_list", lambda: [])
    from fastapi.testclient import TestClient
    c = TestClient(main.app)
    assert len(c.get("/fno-v6-real-today").json()["rows"]) == 1
    j = c.get("/fno-v6-real-today?view=7").json()
    assert j["rows"] == [] and j["paper_only"] is True and j["view"] == 7
    h = open(os.path.join(os.path.dirname(main.__file__), "static", "trade-view7.html"), encoding="utf-8").read()
    assert 'id="rtrades"' in h and "Strategy name" in h and "/fno-v6-real-today?view=7" in h
