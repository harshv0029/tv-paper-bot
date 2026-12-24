"""B-2031: stocks the previous 5-minute sweep did not reach are scanned first in the next one; otherwise the order is unchanged."""
import main

NOW = 1_800_000_000 // 300 * 300


def _run(monkeypatch, done):
    monkeypatch.setattr(main, "WATCHLIST", [{"symbol": x} for x in ("A.NS", "B.NS", "GC=F", "C.NS", "D.NS")])
    monkeypatch.setattr(main, "_SCAN_LAST_DONE", done)
    return main._bar_sweep_candidates(NOW)


def test_missed_stocks_lead_the_next_sweep(monkeypatch):
    prev = NOW - 200  # reached during the previous bar
    assert _run(monkeypatch, {"A.NS": prev, "B.NS": prev, "C.NS": NOW - 500, "D.NS": NOW - 400}) == ["C.NS", "D.NS", "A.NS", "B.NS"]


def test_same_order_after_a_full_sweep_on_the_first_sweep_and_without_scanned_ones(monkeypatch):
    prev = NOW - 200
    assert _run(monkeypatch, {x: prev for x in ("A.NS", "B.NS", "C.NS", "D.NS")}) == ["A.NS", "B.NS", "C.NS", "D.NS"]
    assert _run(monkeypatch, {}) == ["A.NS", "B.NS", "C.NS", "D.NS"]
    assert _run(monkeypatch, {"A.NS": NOW + 5, "B.NS": prev, "C.NS": prev, "D.NS": prev}) == ["B.NS", "C.NS", "D.NS"]  # the tick had A
