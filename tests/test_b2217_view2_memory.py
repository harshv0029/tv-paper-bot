"""B-2217 / B-2114: opening View 2 took several hundred MB (one row per strategy x symbol pair, kept for good) and Render
restarted the bot at 2 GB on 22-Dec 16:07 and 24-Dec 16:12 IST. The page now gets the same table without those rows."""
import threading
import time

import pytest
from fastapi.testclient import TestClient

import main

SYMS = [f"Q{i:03d}.NS" for i in range(12)]


@pytest.fixture(scope="module")
def activity():
    with pytest.MonkeyPatch.context() as mp:  # module fixtures run before conftest's guard: keep the live stack out of the test DB
        mp.setattr(main, "_ensure_viable_stack_hydrated", lambda *a, **k: None)
        rows = [r for r in main._strategy_scan_activity_compute(True)["strategies"] if r.get("status") != "wired_gate_closed"]
    return [r for r in rows if r.get("scan_wired")][:120] + [r for r in rows if not r.get("scan_wired")][:120]


@pytest.fixture
def scanned(monkeypatch, activity):
    today = main.ist_now().strftime("%Y-%m-%d")
    monkeypatch.setattr(main, "_pair_scan_stats", main._PairScanStats())
    monkeypatch.setattr(main, "_symbol_strategy_scans", {})
    monkeypatch.setattr(main, "_pair_scan_day", today)
    monkeypatch.setattr(main, "_symbol_strategy_scans_day", today)
    monkeypatch.setattr(main, "_MATRIX_CACHE", [0.0, None])
    monkeypatch.setattr(main, "_MATRIX_JSON", [None, b""])
    monkeypatch.setattr(main, "_matrix_symbol_universe", lambda extra=(): sorted(set(extra) | {"AAA.NS", "ZZZ.NS"}))
    monkeypatch.setattr(main, "_strategy_scan_activity_compute", lambda *a, **k: {"strategies": activity})
    tags = [r["strategy_tag"] for r in activity][::2]
    for i, t in enumerate(tags):
        for y in SYMS:
            main._symbol_strategy_scans.setdefault(y, set()).add(t)
            main._pair_scan_stats.add(t, y, i + 1)
    return tags


def test_no_row_per_pair_is_built_or_sent(scanned):
    base = main._strategy_symbol_matrix_compute()
    assert "by_symbol" not in base and set(SYMS) <= set(base["symbols_seen"])
    r = TestClient(main.app).get("/strategy-symbol-matrix")
    j = r.json()
    assert j["by_strategy"] and j["notes"] and not any("symbols" in x for x in j["by_strategy"])
    assert len(r.content) < 600 * len(j["by_strategy"]) + 2000


def _walk(q, cat, wired, order, offset, limit):
    """The plain loop over every pair that the page used before."""
    base, out, n = main._matrix_base(), [], 0
    syms = main._matrix_symbol_universe(extra=base["symbols_seen"])
    pairs = [(y, s) for y in syms for s in base["by_strategy"]] if order != "strategy" else \
            [(y, s) for s in base["by_strategy"] for y in syms]
    for y, s in pairs:
        if (cat and s["category"] != cat) or (wired is not None and bool(s["wired"]) != wired):
            continue
        if q and q not in (y + " " + s["strategy"] + " " + s["category"]).lower():
            continue
        if offset <= n < offset + limit:
            out.append((n + 1, y, s["strategy"], s["category"], main._pair_scan_stats.get((s["strategy"], y), [0])[0]))
        n += 1
    return n, out


@pytest.mark.parametrize("order", ["symbol", "strategy"])
@pytest.mark.parametrize("q,cat,wired,offset", [("", "", None, 0), ("", "", True, 77), ("q01", "", None, 45), ("", "buy", None, 13),
                                                ("chan", "buy", False, 7), ("no such text", "", None, 0), ("", "", None, 10 ** 9)])
def test_pages_are_the_same_as_a_walk_over_every_pair(scanned, order, q, cat, wired, offset):
    got = main._strategy_symbol_cross(q, cat, wired, offset, 25, order)
    n, rows = _walk(q, cat, wired, order, offset, 25)
    assert got["total"] == n
    assert [(r["sr"], r["symbol"], r["strategy"], r["category"], r["scans_today"]) for r in got["rows"]] == rows


def test_two_first_calls_build_it_once(scanned, monkeypatch):
    # Built before the pytest flag goes: a real build without it loads the live viable stack into this process and
    # turns the gate tests that run later red.
    calls, table = [], main._strategy_symbol_matrix_compute()
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    def slow_build():
        calls.append(1)
        time.sleep(0.3)
        return table
    monkeypatch.setattr(main, "_strategy_symbol_matrix_compute", slow_build)
    ts = [threading.Thread(target=main._matrix_base) for _ in range(4)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert calls == [1]


def test_page_reads_only_what_is_sent():
    from pathlib import Path
    for v in ("trade-view2.html", "trade-view3.html"):
        src = (Path(main.__file__).parent / "static" / v).read_text()
        assert "m.by_strategy" in src and "m.by_symbol" not in src
