"""B-1911: Render fetch speed - append-only mirror tail rebuild, matrix stale-while-revalidate, request timing."""
import hashlib
import json
import sqlite3
import time

import main


def _db(n):
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, detail TEXT, raw_response TEXT)")
    _add(c, n)
    return c


def _add(c, n):
    for _ in range(n):
        c.execute("INSERT INTO t (ts, detail, raw_response) VALUES (?, ?, ?)", (time.time(), "d" * 7, None))
    c.commit()


def _full(c):
    rows = [dict(r) for r in c.execute("SELECT * FROM t ORDER BY rowid").fetchall()]
    chunks = main._generic_mirror_row_chunks(rows)
    return (len(rows), chunks, [hashlib.sha256(x.encode()).hexdigest() for x in chunks],
            hashlib.sha256("\x1e".join(chunks).encode()).hexdigest())


def _check(c, expect_incremental):
    before = dict(main._generic_mirror_tail.get("t") or {})
    n, texts, hashes, digest = main._generic_mirror_build_append_only(c, "t")
    fn, chunks, fh, fd = _full(c)
    assert (n, hashes, digest) == (fn, fh, fd)
    for i, t in texts.items():
        assert t == chunks[i]
    if expect_incremental:
        assert min(texts or [len(chunks)]) >= before["k"]  # the verified prefix was not rebuilt
    return texts


def test_append_only_build_matches_full_build(monkeypatch):
    monkeypatch.setattr(main, "_generic_mirror_tail", {})
    c = _db(250)
    assert len(_check(c, False)) == 3
    _add(c, 130)  # 380 rows: chunks 2 and 3 rebuilt only
    assert sorted(_check(c, True)) == [2, 3]
    _add(c, 20)  # exactly 400 rows
    assert sorted(_check(c, True)) == [3]
    _check(c, True)  # nothing new: empty tail
    _add(c, 1)
    assert sorted(_check(c, True)) == [4]


def test_prefix_change_forces_full_rebuild(monkeypatch):
    monkeypatch.setattr(main, "_generic_mirror_tail", {})
    c = _db(250)
    _check(c, False)
    c.execute("DELETE FROM t WHERE id = 5")  # e.g. a restore/cleanup touching an old chunk
    c.commit()
    assert len(_check(c, False)) == 3
    c.execute("INSERT INTO t (id, ts, detail) VALUES (5, 1, 'x')")
    c.commit()
    assert len(_check(c, False)) == 3


def test_full_rebuild_every_n_passes(monkeypatch):
    monkeypatch.setattr(main, "_generic_mirror_tail", {})
    monkeypatch.setattr(main, "_GENERIC_MIRROR_FULL_EVERY", 2)
    c = _db(150)
    _check(c, False)
    _check(c, True)
    _check(c, True)
    assert len(_check(c, False)) == 2  # third pass after the full build: full again


def test_empty_table(monkeypatch):
    monkeypatch.setattr(main, "_generic_mirror_tail", {})
    c = _db(0)
    assert _check(c, False) == {}
    _add(c, 3)
    assert sorted(_check(c, True)) == [0]


def test_real_fo_trades_is_append_only_in_code():
    src = open(main.__file__).read()
    for t in main._GENERIC_MIRROR_APPEND_ONLY:
        assert f"UPDATE {t}" not in src and f"DELETE FROM {t}" not in src and f"REPLACE INTO {t}" not in src


def test_matrix_served_stale_and_refreshed_in_background(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    calls = []
    monkeypatch.setattr(main, "_strategy_symbol_matrix_compute", lambda: calls.append(1) or {"v": len(calls)})
    monkeypatch.setattr(main, "_MATRIX_CACHE", [time.time() - 1000, {"v": 0}])
    main._matrix_refreshing.clear()
    assert main._matrix_base() == {"v": 0}  # stale copy at once, no wait
    for _ in range(100):
        if not main._matrix_refreshing.is_set():
            break
        time.sleep(0.02)
    assert calls == [1] and main._matrix_base() == {"v": 1}
    body = main.strategy_symbol_matrix().body
    assert json.loads(body) == {"v": 1}
    assert main.strategy_symbol_matrix().body is body  # serialised once per compute


def test_request_timing_header_and_slow_log(monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(main, "_SLOW_REQ_SEC", 0.0)
    monkeypatch.setattr(main, "_SLOW_REQUESTS", [])
    r = TestClient(main.app).get("/trade-view6")
    assert r.headers.get("server-timing", "").startswith("app;dur=")
    s = main._slow_requests_summary()
    assert s["last"][-1]["path"] == "/trade-view6" and s["by_path"]["/trade-view6"]["n"] == 1


def test_fno_lot_for_one_scan_per_rows_list(monkeypatch):
    """B-1913: the per-expiry lot map is built once per Kotak rows list, not once per paper trade."""
    import datetime as dt
    d1, d2 = dt.date(2026, 12, 24), dt.date(2027, 1, 28)

    class Rows(list):
        scans = 0

        def __iter__(self):
            Rows.scans += 1
            return super().__iter__()

    rows = Rows([(d1, "a", "b", "c", 20)] * 3 + [(d2, "a", "b", "c", 25)] * 2 + [(d2, "a", "b", "c", 0)])
    monkeypatch.setattr(main, "_FNO_KOTAK_CONTRACTS", {"SENSEX": {"rows": rows}})
    monkeypatch.setattr(main, "_FNO_LOT_BY_EXP", {})
    monkeypatch.setattr(main, "_fno_lot_size_cached", lambda u: 99)
    for _ in range(50):
        assert main._fno_lot_for("SENSEX", "SENSEX 24-Dec-2026 80000 CE") == 20
        assert main._fno_lot_for("sensex", "28-Jan-2027") == 25
    assert Rows.scans == 1
    assert main._fno_lot_for("SENSEX", "31-Mar-2027") == 99 and main._fno_lot_for("SENSEX") == 99


def test_view6_snapshot_cached_and_spot_cache_untouched(monkeypatch):
    """B-1914: the Kotak spot loops shadowed `c`, so the View 6 snapshot never cached (every page waited up to 20 s)
    and the last spot entry's ts was reset on every pass (its quote never refreshed)."""
    row = {"contract": "NIFTY 30-Dec-2026 26000 CE", "lastPrice": 10, "pChange": 1}
    spot = {"SENSEX": {"ts": 1.0, "last": 80000.0, "open": 79900.0, "pct": 0.5}}
    monkeypatch.setattr(main, "_FNO_BY_INDEX_CACHE", {"ts": 0.0, "data": None})
    monkeypatch.setattr(main, "_FNO_KOTAK_SPOT_CACHE", spot)
    monkeypatch.setattr(main, "_fno_most_active_fetch", lambda *a, **k: {"lists": {"index_calls": [row]}})
    monkeypatch.setattr(main, "_fno_group_by_index", lambda rows, n: {"NIFTY": list(rows)})
    monkeypatch.setattr(main, "_FNO_INDEX_UNDERLYINGS", ("NIFTY",))
    monkeypatch.setattr(main, "FNO_VIEW6_MIN_ROWS", 0)
    monkeypatch.setattr(main, "_fno_index_day_changes", lambda: {"NIFTY": 0.3})
    monkeypatch.setattr(main, "_fno_kotak_spot", lambda u: None)
    monkeypatch.setattr(main, "_fno_detail_with_kotak_breadth", lambda d, e: d)
    for f in ("_fno_idx_hist_note", "_fno_hist_record", "_fno_tape_record"):
        monkeypatch.setattr(main, f, lambda *a, **k: None)
    snap = main._fno_by_index_snapshot()
    assert snap["ok"] and main._FNO_BY_INDEX_CACHE["data"] is not None
    assert spot["SENSEX"] == {"ts": 1.0, "last": 80000.0, "open": 79900.0, "pct": 0.5}
    assert snap["index_pct"]["SENSEX"] == 0.5 and snap["index_detail"]["SENSEX"]["open"] == 79900.0
    assert main._fno_by_index_snapshot()["cached"] is True


def test_fno_per_var_single_flight(monkeypatch):
    """B-1923: concurrent callers on an expired cache compute once, the rest reuse the fresh result."""
    import threading
    calls = []

    def slow(conn):
        calls.append(1)
        time.sleep(0.3)
        return {"v": len(calls)}

    def cached(conn):  # stands in for the real body: compute only if nothing cached yet
        return main._FNO_PER_VAR_CACHE.setdefault("per_var_test", None) or main._FNO_PER_VAR_CACHE.update(
            per_var_test=slow(conn)) or main._FNO_PER_VAR_CACHE["per_var_test"]

    monkeypatch.setattr(main, "_FNO_PER_VAR_CACHE", {})
    monkeypatch.setattr(main, "_fno_momo_per_var_locked", cached)
    out = []
    ts = [threading.Thread(target=lambda: out.append(main._fno_momo_per_var(None))) for _ in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert calls == [1] and out == [{"v": 1}] * 5
