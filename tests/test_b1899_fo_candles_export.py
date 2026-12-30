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
    monkeypatch.setattr(fo_candle_journal, "export_day_page", lambda *a: pytest.fail("Upstash read off-hours"))
    out = main.fo_option_candles_export_endpoint("2026-12-01")
    assert out["source"] == "none" and out["count"] == 0


def test_bad_day_rejected(db):
    with pytest.raises(HTTPException):
        main.fo_option_candles_export_endpoint("07-12-2026")


def _remote(day, nchunks, per=2, fmt="rowchunks"):
    cols = fo_candle_journal.COLUMNS
    store = {fo_candle_journal._key(day, "meta"): __import__("json").dumps({"chunks": nchunks, "format": fmt})}
    for i in range(nchunks):
        rows = [[f"T{i}-{j}"] + [None] * (len(cols) - 1) for j in range(per)]
        store[fo_candle_journal._key(day, f"r{i}")] = __import__("json").dumps(rows)
    return store


def test_page_parallel_and_bounds():
    st = _remote("2026-12-01", 5)
    pg = fo_candle_journal.export_day_page(st.get, "2026-12-01", 3, 3)
    assert pg["chunks_total"] == 5 and pg["complete"] and [r["instrument_token"] for r in pg["rows"]] == \
        ["T3-0", "T3-1", "T4-0", "T4-1"]
    assert len(fo_candle_journal.export_day_page(st.get, "2026-12-01")["rows"]) == 10  # n <= 0 = all
    del st[fo_candle_journal._key("2026-12-01", "r1")]
    assert fo_candle_journal.export_day_page(st.get, "2026-12-01", 0, 3)["complete"] is False
    assert fo_candle_journal.export_day_page({}.get, "2026-12-01") == {"rows": [], "chunks_total": 0, "complete": True}


def test_endpoint_pages_upstash_and_local_whole(db, monkeypatch):
    st = _remote("2026-12-01", 4)
    monkeypatch.setattr(main, "_upstash_offhours_zero", lambda *a: False)
    monkeypatch.setattr(main, "_upstash_get", st.get)
    out = main.fo_option_candles_export_endpoint("2026-12-01", chunk_from=2, chunk_n=2)
    assert out["source"] == "upstash" and out["count"] == 4 and out["chunks_total"] == 4 and out["complete"]
    lo, _ = fo_candle_journal._day_bounds("2026-12-07")
    with closing(main.get_db()) as c:
        _bar(c, lo + 4 * 3600)
    assert main.fo_option_candles_export_endpoint("2026-12-07", chunk_n=3)["count"] == 1
    assert main.fo_option_candles_export_endpoint("2026-12-07", chunk_from=3, chunk_n=3)["count"] == 0


def test_fetch_script_joins_pages_and_drops_incomplete():
    import os
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
    import fo_candles_fetch as F
    pages = {0: {"source": "upstash", "chunks_total": 5, "complete": True, "rows": [1, 2]},
             2: {"complete": True, "rows": [3]}, 4: {"complete": True, "rows": [4]}}
    res = F.fetch_day("d", get=lambda d, s, n: pages.get(s), page=2)
    assert res["rows"] == [1, 2, 3, 4] and res["count"] == 4
    pages[2] = None
    assert F.fetch_day("d", get=lambda d, s, n: pages.get(s), page=2) is None
    local = {"source": "local", "chunks_total": None, "rows": [9]}
    assert F.fetch_day("d", get=lambda d, s, n: local if s == 0 else None)["count"] == 1


def test_local_day_is_paged_b2197(db, monkeypatch):
    monkeypatch.setattr(fo_candle_journal, "ROWS_PER_CHUNK", 2)
    lo, _ = fo_candle_journal._day_bounds("2026-12-07")
    with closing(main.get_db()) as c:
        for i in range(5):
            _bar(c, lo + 4 * 3600 + 300 * i)
    a, b, z = (main.fo_option_candles_export_endpoint("2026-12-07", chunk_from=f, chunk_n=2) for f in (0, 2, 4))
    assert (a["count"], b["count"], z["count"]) == (4, 1, 0) and a["chunks_total"] == 3 and a["source"] == "local"
    assert main.fo_option_candles_export_endpoint("2026-12-07")["count"] == 5


def test_export_never_commits_b2197():
    import pathlib
    y = (pathlib.Path(main.__file__).parent / ".github/workflows/fo-candles-export.yml").read_text()
    assert "git commit" not in y and "gh release upload market-data-v1" in y


def test_a_late_start_exports_the_previous_weekday_b2197():
    import pathlib
    y = pathlib.Path(__file__).resolve().parents[1].joinpath(".github/workflows/fo-candles-export.yml").read_text()
    assert "-lt 1535" in y and "for d in ${DAYS:-$D}" in y and "-ge 6" in y
