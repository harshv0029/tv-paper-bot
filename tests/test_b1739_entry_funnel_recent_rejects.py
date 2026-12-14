"""B-1739: /entry-funnel?rejects=N lists the last N rejected real-entry triggers per category with symbol,
strategy, status, reject flag, trigger price and IST time; off by default (View 4 polls every 30 s)."""
import os
import tempfile

import main


def _setup(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    main.DB_PATH = path
    main.init_db()
    monkeypatch.setattr(main, "strategy_scan_activity", lambda include_unwired=False: {"strategies": [
        {"strategy_tag": "t1", "categories": ["swing"], "status": "live_wired", "scans_today": 5,
         "successful_entries_today": 1}]})


def test_recent_rejects_off_by_default(monkeypatch):
    _setup(monkeypatch)
    conn = main.get_db()
    main._log_real_attempt(conn, "AAA.NS", "B", "skipped_insufficient_real_qty", price_est=101.5, strategy="t1")
    conn.close()
    assert "recent_rejects" not in main.entry_funnel()["categories"]["swing"]


def test_recent_rejects_fields_order_limit_and_no_capital(monkeypatch):
    _setup(monkeypatch)
    conn = main.get_db()
    main._log_real_attempt(conn, "AAA.NS", "B", "skipped_insufficient_real_qty", price_est=101.5,
                           qty=7, notional_inr=98765431, detail="capital Rs98765431 secret", strategy="t1")
    main._log_real_attempt(conn, "BBB.NS", "B", "skipped_strategy_not_viable", price_est=55.0, strategy="t1")
    main._log_real_attempt(conn, "CCC.NS", "B", "confirmed", price_est=10.0, strategy="t1")
    main._log_real_attempt(conn, "DDD.NS", "B", "skipped_low_balance", price_est=20.0, strategy="t1")
    conn.close()
    cats = main.entry_funnel(rejects=2)["categories"]
    rr = cats["swing"]["recent_rejects"]
    assert [r["symbol"] for r in rr] == ["DDD.NS", "BBB.NS"]  # newest first, placed row excluded, limit 2
    assert rr[1] == {**rr[1], "strategy": "t1", "status": "skipped_strategy_not_viable", "flag": "viability",
                     "trigger_price": 55.0}
    assert rr[0]["flag"] == "money" and rr[0]["ist"].endswith(" IST")
    assert cats["buy"]["recent_rejects"] == []
    full = main.entry_funnel(rejects=10)["categories"]["swing"]["recent_rejects"]
    assert len(full) == 3 and "98765431" not in str(full) and "secret" not in str(full)
