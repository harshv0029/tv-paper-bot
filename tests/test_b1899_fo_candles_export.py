"""B-1899: read-only fo_option_candles day export for the B-1897 replay; Upstash only while awake (B-1865)."""
from contextlib import closing

import pytest
from fastapi import HTTPException

import fo_candle_journal
import main


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"), raising=False)
    main.init_db()


def _bar(c, ts, und="NIFTY"):
    cols = fo_candle_journal.COLUMNS
    vals = {k: None for k in cols}
    vals.update(instrument_token="T1", kotak_trading_symbol="NIFTYXCE", underlying=und, kind="option", right="CE",
                bucket_start_ts=ts, open=1.0, high=2.0, low=0.5, close=1.5, tick_count=3)
    c.execute(f"INSERT INTO fo_option_candles ({','.join(k for k in cols if vals[k] is not None)}) VALUES "
              f"({','.join('?' for k in cols if vals[k] is not None)})", tuple(v for v in vals.values() if v is not None))
    c.commit()


def test_local_day_export_and_filter(db):
    lo, _ = fo_candle_journal._day_bounds("2026-12-07")
    with closing(main.get_db()) as c:
        _bar(c, lo + 4 * 3600)
        _bar(c, lo + 4 * 3600 + 300, und="BANKNIFTY")
        _bar(c, lo - 600)  # previous IST day
    out = main.fo_option_candles_export_endpoint("2026-12-07")
    assert out["source"] == "local" and out["count"] == 2
    assert main.fo_option_candles_export_endpoint("2026-12-07", "nifty")["count"] == 1


def test_offhours_never_reads_upstash(db, monkeypatch):
    monkeypatch.setattr(main, "_upstash_offhours_zero", lambda *a: True)
    monkeypatch.setattr(fo_candle_journal, "export_day_rows", lambda *a: pytest.fail("Upstash read off-hours"))
    out = main.fo_option_candles_export_endpoint("2026-12-01")
    assert out["source"] == "none" and out["count"] == 0


def test_bad_day_rejected(db):
    with pytest.raises(HTTPException):
        main.fo_option_candles_export_endpoint("07-12-2026")
