"""B-1846 (user 2026-12-03 "Fix the View 6 page slowness"): View 6 per-variant totals come from one narrow query,
reused while fno_momo_paper_trades is unchanged, and refreshed at once when a trade opens or closes. WAL is on."""
import os
import tempfile
from contextlib import closing

import pytest

import main


@pytest.fixture
def db(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "_fno_lot_size_cached", lambda u, *a, **k: 65)
    main._FNO_PER_VAR_CACHE.update(key=None, ts=0.0, per_var=None)
    return path


def _ins(conn, tag, day, ts, net, status="closed", contract="NIFTY 25000 CE 08-Dec-2026"):
    conn.execute("INSERT INTO fno_momo_paper_trades (tag, day, status, contract, underlying, option_type, opened_ts, "
                 "entry_price, peak_price, stop_price, close_ts, net_pct, close_reason, price_path) "
                 "VALUES (?, ?, ?, ?, 'NIFTY', 'CE', ?, 100, 100, 95, ?, ?, 'trailing_sl', ?)",
                 (tag, day, status, contract, ts, ts + 60 if status == "closed" else None, net, "[" + "1," * 500 + "1]"))
    conn.commit()


def test_wal_is_on(db):
    with closing(main.get_db()) as c:
        assert c.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"


def test_totals_match_and_refresh_on_change(db):
    t1, t2 = main.FNO_MOMO_ALL_VARIANTS[0]["tag"], main.FNO_MOMO_ALL_VARIANTS[1]["tag"]
    with closing(main.get_db()) as c:
        _ins(c, t1, "2026-12-01", 1_000_000.0, 10.0)
        _ins(c, t1, "2026-12-02", 1_090_000.0, -5.0)
        _ins(c, t2, "2026-12-02", 1_100_000.0, 3.0)
    v = main.fno_momo_paper(limit=1)["variants"]
    assert (v[t1]["n"], v[t1]["net_pct_sum"], v[t1]["first_day"]) == (2, 5.0, "2026-12-01")
    assert v[t1]["net_pnl_inr"] == round(6500 * 0.10 + 6500 * -0.05, 2)
    assert v[t1]["daily"]["2026-12-02"]["n"] == 1 and v[t2]["n"] == 1
    v[t1]["n"] = 999  # a caller's mutation must not leak into the cache
    assert main.fno_momo_paper(limit=1)["variants"][t1]["n"] == 2
    with closing(main.get_db()) as c:
        _ins(c, t1, "2026-12-03", 1_200_000.0, 20.0)
    assert main.fno_momo_paper(limit=1)["variants"][t1]["n"] == 3, "a new closed trade is seen at once"
    with closing(main.get_db()) as c:
        _ins(c, t1, "2026-12-03", 1_300_000.0, None, status="open")
        assert main.fno_momo_paper(limit=1)["variants"][t1]["n"] == 3
        c.execute("UPDATE fno_momo_paper_trades SET status='closed', net_pct=4.0, close_ts=? WHERE status='open'",
                  (1_300_100.0,))
        c.commit()
    assert main.fno_momo_paper(limit=1)["variants"][t1]["n"] == 4, "a close of an open trade is seen at once"


def test_cache_skips_the_full_scan(db, monkeypatch):
    t1 = main.FNO_MOMO_ALL_VARIANTS[0]["tag"]
    with closing(main.get_db()) as c:
        _ins(c, t1, "2026-12-01", 1_000_000.0, 10.0)
    main.fno_momo_paper(limit=1)
    calls = []
    real = main._fno_v6_n_distinct
    monkeypatch.setattr(main, "_fno_v6_n_distinct", lambda *a: calls.append(1) or real(*a))
    main.fno_momo_paper(limit=1)
    assert calls == [], "unchanged table: cached totals reused"
