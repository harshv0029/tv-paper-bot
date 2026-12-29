"""B-2245: a stock the account cannot buy with the rule's stop takes no daily pattern place and no Kotak read; the size rules stay the same."""
import json
import time

import pytest

import main
import paper_hold
from tests.test_b2213_pattern_entries import TODAY, _frame, run  # noqa: F401


@pytest.fixture
def cash(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "s.db"))
    main.init_db()
    monkeypatch.setitem(main._real_capital_cache, "value", 43646.61)
    monkeypatch.setitem(main._real_capital_cache, "fetched_at", time.time())
    monkeypatch.setattr(main, "_refresh_real_capital_cache", lambda: pytest.fail("no Kotak read here"))
    monkeypatch.setattr(main, "_swing_stopout_cluster", lambda c: False)


def test_same_size_as_the_real_order(cash, monkeypatch):
    with main.closing(main.get_db()) as conn:
        f = lambda px, stop: main._swing_too_small(conn, "TCS.NS", px, stop)  # noqa: E731
        assert f(2500, 2080)[0] == "skipped_insufficient_real_qty"   # Rs 218 / 420 = 0 shares
        assert f(300, 266)[0] == "skipped_dp_min_notional"           # 6 shares, Rs 1,800
        assert f(300, 290) is None                                   # 21 shares, Rs 6,300
        monkeypatch.setattr(main, "_refresh_real_capital_cache", lambda: None)
        for px, stop in ((2500, 2080), (300, 266), (300, 290), (300, 287), (300, 285), (5000, 4900)):
            q = min(main._real_swing_qty_by_risk(conn, "TCS.NS", px, stop), int(43646.61 / px))
            assert (f(px, stop) is None) == (q > 0 and main._dp_min_notional_block(q, px) is None)


def test_unknown_cash_leaves_it_to_the_order_path(cash, monkeypatch):
    with main.closing(main.get_db()) as conn:
        monkeypatch.setitem(main._real_capital_cache, "value", 0.0)
        assert main._swing_too_small(conn, "TCS.NS", 2500, 2080) is None
        monkeypatch.setattr(main, "get_scheduler_capital_inr", lambda: 1 / 0)
        assert main._swing_too_small(conn, "TCS.NS", 2500, 2080) is None


def _small(monkeypatch, names):
    log = []
    monkeypatch.setattr(main, "is_real_swing_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "_swing_too_small", lambda c, s, px, sl: ("skipped_dp_min_notional", "small") if s in names else None)
    monkeypatch.setattr(main, "_log_real_attempt", lambda c, s, side, status, **k: log.append((s, status, k["strategy"])))
    return log


def test_small_stocks_take_no_place(run, monkeypatch):  # noqa: F811
    go, fires, real = run
    log = _small(monkeypatch, "ABC")
    fires.update({s: {"r": True} for s in "ABCDEFG"})
    main._SWING_LIVE_PX.update({s: 110.0 for s in "ABCDEFG"})
    assert [r[0] for r in go("ABCDEFG")] == ["D", "E", "F"]          # three places, all for stocks that can be bought
    assert [r[0] for r in real] == ["D", "E", "F"]
    assert log == [(s, "skipped_dp_min_notional", "real_rule") for s in "ABC"]


def test_small_stock_enters_once_it_fits(run, monkeypatch):  # noqa: F811
    go, fires, _real = run
    small = {"A"}
    _small(monkeypatch, small)
    fires.update(A={"r": True})
    main._SWING_LIVE_PX["A"] = 110.0
    assert go("A") == []
    small.clear()
    assert [r[0] for r in go("A")] == ["A"]


def test_paper_trades_do_not_use_up_real_places(run, monkeypatch):  # noqa: F811
    go, fires, real = run
    _small(monkeypatch, "")
    fires.update({s: {"p": True} for s in "ABCD"})
    main._SWING_LIVE_PX.update({s: 110.0 for s in "ABCDEFGHI"})
    assert len(go("ABCD")) == 3                                       # paper-only rules: three a day as before
    real.clear()
    fires.update({s: {"r": True} for s in "EFGH"}, I={"p": True})
    assert [r[0] for r in go("EFGHI")][3:] == ["E", "F", "G"]         # then three real places, never a fourth
    assert [r[0] for r in real] == ["E", "F", "G"]
    with main.closing(main.get_db()) as conn:
        assert main._pattern_opened_today(conn) == (6, 3)
        flags = [json.loads(r[0]).get("paper_only") for r in conn.execute("SELECT raw_payload FROM trades ORDER BY id")]
    assert flags == [True] * 3 + [None] * 3


def test_held_on_paper_no_hand_over_for_a_small_stock(cash, monkeypatch):
    monkeypatch.setattr(paper_hold, "begin", lambda *a: pytest.fail("no hand-over"))
    monkeypatch.setitem(paper_hold._WIN, "n", 7)
    log = []
    monkeypatch.setattr(main, "_log_real_attempt", lambda c, s, side, status, **k: log.append((s, status)))
    with main.closing(main.get_db()) as conn:
        assert paper_hold.swing_enter(main, conn, "TCS.NS", "x", 2500.0, 2080.0, 70.0, TODAY, 1.0, 43646.0) == "none"
    assert log == [("TCS.NS", "skipped_insufficient_real_qty")] and paper_hold._WIN["n"] == 7
