"""B-1922 (user 2026-12-08): a View 7 trade carried to a later day exits at that day's live prices and its P&L is
stamped on the exit date."""
import datetime as dt
import json
import time
from contextlib import closing

import main


def _row(tag, day):
    return {"tag": tag, "day": day, "legs": json.dumps([{"contract": "C1", "last": 10.0}]), "structure": "x",
            "last_value": 10.0, "last_ts": time.time(), "opened_ts": time.time()}


def test_carried_position_closes_at_live_price(monkeypatch):
    tag = main._fml.VARIANTS[0]["tag"]
    got = []
    monkeypatch.setattr(main, "_fno_ml_close", lambda c, row, var, legs, m, why, ts: got.append((why, legs[0]["last"])) or {})
    monkeypatch.setattr(main._fml, "mark", lambda legs: legs[0]["last"])
    now = dt.datetime(2026, 12, 9, 10, 0)
    r = dict(_row(tag, "2026-12-08"), underlying="NIFTY")
    main._fno_ml_manage(None, r, now, time.time(), {"NIFTY": ([{"contract": "C1", "lastPrice": 12.5}], None)})
    assert got[-1] == ("next_day_exit", 12.5)
    main._fno_ml_manage(None, r, now, time.time(), {})
    assert got[-1][0] == "stale_prev_day_close"


def test_daily_pnl_stamped_on_exit_date(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"), raising=False)
    main.init_db()
    tag = main._fml.VARIANTS[0]["tag"]
    exit_ts = dt.datetime(2026, 12, 9, 4, 0, tzinfo=dt.timezone.utc).timestamp()  # 09:30 IST on 9 Dec
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO fno_ml_paper_trades (tag, day, status, structure, underlying, legs, net_pct, net_pts, "
                  "capital_pts, close_reason, close_ts, opened_ts, entry_value, peak_value, trough_value) VALUES "
                  "(?, '2026-12-08', 'closed', 'x', 'NIFTY', '[]', 1.5, 3, 100, 'next_day_exit', ?, ?, 1, 1, 1)", (tag, exit_ts, exit_ts - 86400))
        c.commit()
        daily = main._fno_ml_variants(c)[tag]["daily"]
    assert list(daily) == ["2026-12-09"]
