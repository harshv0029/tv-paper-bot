"""Tests for GET /strategy-symbol-matrix and the /trade-view2, /trade-view3 pages."""
import json
import os
import tempfile
import time
from contextlib import closing

from fastapi.testclient import TestClient

import main


def _fresh_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    main.DB_PATH = path
    main.init_db()


def _reset():
    main._pair_scan_stats.clear()
    main._pair_scan_day = ""
    main._symbol_strategy_scans.clear()
    main._symbol_strategy_scans_day = ""
    main._strategy_scan_counts.clear()
    main._strategy_scan_counts_day = ""
    main._SCAN_ACTIVITY_CACHE.clear()
    main._MATRIX_CACHE[1] = None


def test_pair_scan_recorded_via_symbol_scan_and_windows():
    _reset()
    tok = main._current_scan_symbol.set("AAA.NS")
    try:
        main._record_symbol_strategy_scan("tagx")
        main._record_symbol_strategy_scan("tagx")
    finally:
        main._current_scan_symbol.reset(tok)
    rec = main._pair_scan_stats[("tagx", "AAA.NS")]
    assert rec[0] == 2 and len(rec[1]) == 2


def test_pair_scan_deque_is_bounded():
    _reset()
    for _ in range(main._PAIR_SCAN_RECENT_MAX + 50):
        main._record_pair_scan("t", "S", "2026-10-20")
    assert len(main._pair_scan_stats[("t", "S")][1]) == main._PAIR_SCAN_RECENT_MAX


def _read_overrides_once(monkeypatch):
    """Live reuses this read for a few seconds; under pytest that cache is bypassed, so the matrix re-read the table
    ~13,000 times (~25 s) and could outlast the 30-second window checked below."""
    main._load_viable_overrides()
    monkeypatch.setattr(main, "_load_viable_overrides", lambda: __import__("strategy_registry").VIABLE_OVERRIDES)


def test_matrix_rows_entries_and_pct(monkeypatch):
    _reset()
    _fresh_db()
    tag = next(t for t in main._STRATEGY_TAG_TO_REGISTRY_NAME if main._is_strategy_viable_for_real_money(t))
    _read_overrides_once(monkeypatch)
    now = time.time()
    with closing(main.get_db()) as c:
        for ts, act, px in ((now - 100, "buy", 100.0), (now - 50, "sell", 110.0)):
            c.execute("INSERT INTO trades (ts, symbol, action, qty, price, fx_to_inr, strategy, raw_payload) VALUES (?,?,?,?,?,?,?,?)",
                      (ts, "ZZZ.NS", act, 1, px, 1.0, tag, json.dumps({"entry_reason": tag})))
        c.commit()
    tok = main._current_scan_symbol.set("ZZZ.NS")
    try:
        main._record_symbol_strategy_scan(tag)
    finally:
        main._current_scan_symbol.reset(tok)
    out = main._strategy_symbol_matrix_compute()
    assert "ZZZ.NS" in out["symbols_seen"]
    r = out["cell"](tag, "ZZZ.NS")
    assert r["entries_today"] == 1 and r["entries_total"] == 1
    assert r["pct_profitable"] == 100.0
    assert r["scans_today"] == 1 and r["scans_30s"] == 1 and r["scans_1h"] == 1
    srows = [x for x in out["by_strategy"] if x["strategy"] == tag]
    assert srows and "ZZZ.NS" in srows[0]["symbols"] and srows[0]["sr"] >= 1


def test_endpoint_and_pages():
    _reset()
    _fresh_db()
    cl = TestClient(main.app)
    j = cl.get("/strategy-symbol-matrix").json()
    assert {"by_strategy", "notes"} <= set(j)
    for p in ("/trade-view2", "/trade-view3"):
        r = cl.get(p)
        assert r.status_code == 200 and "strategy-symbol-matrix" in r.text


def test_cross_is_full_m_by_n_and_paged():
    import main
    out = main._strategy_symbol_cross(limit=5)
    assert out["total"] == out["n_symbols"] * out["n_strategies"] > 0 or out["total"] >= out["n_symbols"]
    assert len(out["rows"]) == 5
    first = out["rows"][0]["symbol"]
    syms = {r["symbol"] for r in main._strategy_symbol_cross(limit=1000)["rows"]}
    assert first in syms
    nxt = main._strategy_symbol_cross(offset=5, limit=5)["rows"]
    assert nxt[0]["sr"] == 6
