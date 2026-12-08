"""B-1909: a multi-day row (swing long/short, tracked_union) is never deleted on one partial Kotak answer, off a
calendar trading day, in a mock session or before 09:15 IST; its tag is journaled and recoverable."""
import datetime as dt
import json
import os
import tempfile
from contextlib import closing
from unittest.mock import patch

import main

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _db():
    main.DB_PATH = os.path.join(tempfile.mkdtemp(), "t.db")
    main.init_db()
    main._GHOST_PENDING.clear()


def _swing(c, sym="NHPC", strat="oneil_pivot__breakout__long__1w__atr3_chase10_h26_rsnone__v2"):
    c.execute("INSERT INTO real_positions_swing (symbol, kotak_trading_symbol, qty, entry_price, opened_at, day, "
              "stop_loss, strategy) VALUES (?,?,5,76.3,1794541558.6,'2026-11-13',70.0,?)", (f"{sym}.NS", f"{sym}-EQ", strat))
    c.commit()


def _reconcile(holdings, orders=None, session=True):
    with patch("kotak_neo.positions", return_value={"data": []}), patch("kotak_neo.limits", return_value={}), \
         patch("kotak_neo.order_report", return_value={"data": orders or []}), \
         patch.object(main, "_kotak_holdings_open_by_trdsym", return_value=holdings), \
         patch.object(main, "_ghost_session_ok", return_value=session):
        return main._reconcile_real_positions_core(adopt=None)


def _n(table="real_positions_swing"):
    with closing(main.get_db()) as c:
        return c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_session_gate_calendar_mock_and_time():
    sat = dt.datetime(2026, 12, 5, 10, 0, tzinfo=IST)
    mon = dt.datetime(2026, 12, 7, 10, 0, tzinfo=IST)
    assert not main._ghost_session_ok(sat)  # Saturday mock session: never prunes
    with patch.object(main, "_mock_session_check", return_value=None):
        assert main._ghost_session_ok(mon)
        assert not main._ghost_session_ok(mon.replace(hour=9, minute=10))  # pre-open
    with patch.object(main, "_mock_session_check", return_value={"ticks": 69}):
        assert not main._ghost_session_ok(mon)


def test_saturday_partial_holdings_keeps_all_rows():
    """The 05-Dec incident: holdings() returns 0 of our rows in a mock session -> nothing is deleted."""
    _db()
    with closing(main.get_db()) as c:
        for s in ("NHPC", "PNB", "GAIL"):
            _swing(c, s)
    for _ in range(5):
        res = _reconcile({"OTHER-EQ": {"qty": 1, "avg_price": 1.0, "symbol": "OTHER"}}, session=False)
    assert _n() == 3 and res["removed_ghost_count"] == 0


def test_one_partial_answer_in_session_is_not_enough():
    _db()
    with closing(main.get_db()) as c:
        _swing(c)
    _reconcile({})
    _reconcile({})
    assert _n() == 1  # 2 passes, no sell evidence -> kept
    _reconcile({"NHPC-EQ": {"qty": 5, "avg_price": 76.3, "symbol": "NHPC"}})  # back again: count resets
    assert ("real_positions_swing", "NHPC-EQ") not in main._GHOST_PENDING


def test_confirmed_absence_over_time_deletes_and_journals_tag():
    _db()
    with closing(main.get_db()) as c:
        _swing(c)
    with patch.object(main, "GHOST_CONFIRM_SECONDS", 0):
        for _ in range(main.GHOST_CONFIRM_PASSES):
            _reconcile({})
    assert _n() == 0
    with closing(main.get_db()) as c:
        ev = c.execute("SELECT detail FROM real_order_events WHERE event='ghost_removed' "
                       "AND kotak_trading_symbol='NHPC-EQ'").fetchall()
        assert ev and "oneil_pivot__breakout" in ev[0]["detail"]
        kt = main._swing_known_tag(c, "NHPC-EQ")
    assert kt["strategy"].startswith("oneil_pivot__breakout") and kt["day"] == "2026-11-13"


def test_kotak_sell_evidence_deletes_at_once():
    _db()
    with closing(main.get_db()) as c:
        _swing(c)
    res = _reconcile({}, orders=[{"trdSym": "NHPC-EQ", "trnsTp": "S", "ordSt": "complete"}])
    assert _n() == 0 and res["removed_ghost_count"] == 1


def test_sold_today_sources():
    pos = [{"trdSym": "A-EQ", "flSellQty": "2"}, {"trdSym": "B-EQ", "flSellQty": "0"}]
    orders = [{"trdSym": "C-EQ", "trnsTp": "S", "ordSt": "complete"}, {"trdSym": "D-EQ", "trnsTp": "S", "ordSt": "open"},
              {"trdSym": "E-EQ", "trnsTp": "B", "ordSt": "complete"}]
    assert main._ghost_sold_today(pos, orders) == {"A-EQ", "C-EQ"}


def test_tracked_union_not_pruned_off_session():
    _db()
    hold = {"NHPC-EQ": {"qty": 5, "avg_price": 76.3, "symbol": "NHPC"}}
    with closing(main.get_db()) as c:
        main._tracked_union_persist(c, {}, hold, set(), False)
        for _ in range(4):
            main._tracked_union_persist(c, {}, {}, set(), False)  # mock-session partial answer
        assert c.execute("SELECT COUNT(*) FROM tracked_union").fetchone()[0] == 1
