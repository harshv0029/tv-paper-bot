"""B-1839: View 7 rows restored from a stale copy (or left by a down bot) are voided, never closed at a wrong-time P&L."""
import datetime as dt
import os
import tempfile
from contextlib import closing

import pytest

import fno_multileg as fml
import main

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
T = dt.datetime(2026, 12, 2, 11, 0, tzinfo=IST)
T0 = 1_800_000_000.0
STRAD = next(v for v in fml.VARIANTS if v["structure"] == "lstrad" and v["exit"] == "trail5_hold30")


def _rows():
    out = []
    for k in range(24800, 25250, 50):
        for ot in ("CE", "PE"):
            d = (k - 25000) / 50.0
            px = max(5.0, 100.0 - 20 * d if ot == "CE" else 100.0 + 20 * d)
            out.append({"contract": f"NIFTY 02-Dec-2026 {k} {ot}", "strikePrice": float(k), "optionType": ot,
                        "lastPrice": px, "expiryDate": "02-Dec-2026"})
    return out


@pytest.fixture(autouse=True)
def db(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda **k: None)
    monkeypatch.setattr(main, "_fno_lot_size_cached", lambda u, *a, **k: 75)
    monkeypatch.setitem(main._FNO_ML_OVERHELD_DONE, "done", False)
    yield


def _open(c):
    legs, _ = fml.build(STRAD, _rows(), 25000.0)
    main._fno_ml_open(c, STRAD, "NIFTY", legs, "t", T0, "2026-12-02", {})
    return c.execute("SELECT * FROM fno_ml_paper_trades").fetchone()


def test_gap_over_10_min_closes_as_stale_and_is_excluded():
    with closing(main.get_db()) as c:
        row = _open(c)
        out = main._fno_ml_manage(c, row, T, T0 + 3 * 3600, {"NIFTY": (_rows(), 25000.0)})
        assert [a["reason"] for a in out] == ["stale_gap_close"]
        st = main._fno_ml_variants(c)[STRAD["tag"]]
        r = c.execute("SELECT close_reason, close_value, entry_value FROM fno_ml_paper_trades").fetchone()
        assert r["close_reason"] == "stale_gap_close" and r["close_value"] == r["entry_value"]
        assert st.get("n", 0) == 0, st


def test_fresh_row_is_managed_normally():
    with closing(main.get_db()) as c:
        row = _open(c)
        assert main._fno_ml_manage(c, row, T, T0 + 60, {"NIFTY": (_rows(), 25000.0)}) == []
        assert c.execute("SELECT status FROM fno_ml_paper_trades").fetchone()[0] == "open"


def test_overheld_max_hold_rows_voided_once_and_ontime_kept():
    with closing(main.get_db()) as c:
        _open(c)
        _open(c)
        ids = [r[0] for r in c.execute("SELECT id FROM fno_ml_paper_trades ORDER BY id")]
        c.execute("UPDATE fno_ml_paper_trades SET status='closed', close_reason='max_hold', close_ts=? WHERE id=?",
                  (T0 + 198 * 60, ids[0]))
        c.execute("UPDATE fno_ml_paper_trades SET status='closed', close_reason='max_hold', close_ts=? WHERE id=?",
                  (T0 + 31 * 60, ids[1]))
        assert main._fno_ml_void_overheld(c) == 1
        assert main._fno_ml_void_overheld(c) == 0
        why = [r[0] for r in c.execute("SELECT close_reason FROM fno_ml_paper_trades ORDER BY id")]
        assert why == ["stale_overheld_max_hold", "max_hold"]
