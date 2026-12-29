"""B-2213: the daily pattern rules enter at the live price, at most 3 a day over all passes, real-money rules first.
User 2026-12-28 (B-2219): a test on about 200 stocks is good enough for real money, so View 1 alone judges these rules."""
import json
import time

import numpy as np
import pandas as pd
import pytest

import main

TODAY, PREV = "2026-12-28", "2026-12-24"


def _frame(last=PREV, n=200):
    d = pd.bdate_range(end=last, periods=n)
    px = np.full(n, 100.0)
    return pd.DataFrame({"Date": d.strftime("%Y-%m-%d"), "Open": px, "High": px + 1, "Low": px - 1, "Close": px, "Volume": 1e6})


@pytest.fixture
def run(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    cells = (("paper_rule", "p", 20, 2.0), ("real_rule", "r", 20, 2.0))
    monkeypatch.setattr(main, "_PATTERN_LIVE_CELLS", cells)
    monkeypatch.setattr(main, "_viability_once_switch", lambda: lambda t: t == "real_rule")
    monkeypatch.setattr(main, "_add_nse_trading_days", lambda d, n: TODAY if d == PREV else "2026-12-29")
    monkeypatch.setattr(main, "_swing_position_size", lambda *a, **k: 5)
    real = []
    monkeypatch.setattr(main, "_maybe_place_real_swing_entry", lambda c, s, q, px, sl, tag, *a: real.append((s, px, tag)))
    fires = {}
    monkeypatch.setattr(main, "_pattern_fresh_cached", lambda s, *a: fires[s])
    for f in ("_pattern_fresh_cache_flush", "_trim_native_heap", "_record_strategy_scan", "_record_symbol_strategy_scan"):
        monkeypatch.setattr(main, f, lambda *a, **k: None)
    main._SWING_LIVE_PX.clear()

    def go(syms, last=PREV):
        with main.closing(main.get_db()) as conn:
            main._run_pattern_cell_entries(conn, {s: _frame(last) for s in syms}, 1e5, TODAY)
            return [tuple(r) for r in conn.execute("SELECT symbol, strategy, entry_price FROM signal_state_swing ORDER BY rowid")]
    yield go, fires, real
    main._SWING_LIVE_PX.clear()


def test_limit_holds_over_all_passes_and_real_rules_go_first(run):
    go, fires, real = run
    fires.update(A={"p": True}, B={"p": True}, C={"p": True}, D={"p": True, "r": True}, E={"r": True})
    main._SWING_LIVE_PX.update({s: 110.0 for s in "ABCDE"})
    rows = go("ABCDE")
    assert [r[:2] for r in rows] == [("D", "real_rule"), ("E", "real_rule"), ("A", "paper_rule")]
    assert all(r[2] == 110.0 for r in rows) and [r[1] for r in real] == [110.0] * 3  # the live price, not yesterday's 100
    assert len(go("ABCDE")) == 3  # the next 15-minute pass opens nothing more


def test_no_live_price_or_an_old_candle_means_no_entry(run):
    go, fires, _real = run
    fires.update(A={"p": True})
    assert go("A") == []
    main._SWING_LIVE_PX["A"] = 110.0
    assert go("A", last="2026-12-23") == []
    assert len(go("A")) == 1


def test_yesterdays_entries_do_not_count(run):
    go, fires, _real = run
    with main.closing(main.get_db()) as conn:
        for ts in (time.time() - 86400 * 2,) * 3:
            conn.execute("INSERT INTO trades (ts, symbol, action, qty, price, fx_to_inr, strategy, raw_payload) VALUES (?, 'Z', 'buy', 1, 1, 1, ?, ?)",
                         (ts, main.SWING_STRATEGY_TAG, json.dumps({"entry_reason": "paper_rule"})))
        conn.commit()
    fires.update(A={"p": True})
    main._SWING_LIVE_PX["A"] = 110.0
    assert len(go("A")) == 1
