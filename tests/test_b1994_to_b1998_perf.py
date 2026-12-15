"""B-1994..B-1998: speed/memory fixes. Kotak is mocked; no real order or network call is made."""
import datetime as dt
import time
from contextlib import closing

import pytest

import kotak_live_feed
import kotak_neo
import kotak_real_orders as kro
import main

_REAL_GET_LIVE_TICK = kotak_live_feed.get_live_tick


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"), raising=False)
    main.init_db()
    with closing(main.get_db()) as c:
        yield c


def _add_swing(c, sym, qty=5, strategy="holding_atr_stop", day="2026-11-17"):
    c.execute("INSERT INTO real_positions_swing (symbol, kotak_trading_symbol, qty, entry_price, opened_at, day, "
              "stop_loss, sl_order_id, strategy) VALUES (?,?,?,?,?,?,?,?,?)",
              (sym, sym.replace(".NS", "-EQ"), qty, 100.0, 1.0, day, 90.0, "SL1", strategy))
    c.commit()


class _Kotak:
    """Counts every Kotak read; holdings/positions/book are plain lists the test may change."""

    def __init__(self, monkeypatch, holdings, book=None):
        self.n = {"holdings": 0, "positions": 0, "order_report": 0}
        self.holdings, self.book = holdings, list(book or [])
        monkeypatch.setattr(kotak_neo, "holdings", self._h)
        monkeypatch.setattr(kotak_neo, "positions", self._p)
        monkeypatch.setattr(kotak_neo, "order_report", self._o)

    def _h(self):
        self.n["holdings"] += 1
        return {"data": [{"exchangeSegment": "nse_cm", "symbol": s, "series": "EQ", "quantity": q, "averagePrice": 100}
                         for s, q in self.holdings.items()]}

    def _p(self):
        self.n["positions"] += 1
        return {"data": []}

    def _o(self, *a, **k):
        self.n["order_report"] += 1
        return {"data": list(self.book)}


def _in_session(monkeypatch):
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 11, 19, 11, 0))
    monkeypatch.setattr(main, "_nse_closed_day", lambda n: False)


# ---- B-1994 -------------------------------------------------------------------------------------------------------

def test_b1994_time_exit_sweep_reads_holdings_once_and_rereads_book_after_orders(db, monkeypatch):
    _in_session(monkeypatch)
    for s in ("AAA.NS", "BBB.NS", "CCC.NS"):
        _add_swing(db, s)
    k = _Kotak(monkeypatch, {"AAA": 5, "BBB": 5, "CCC": 5})
    calls = []
    monkeypatch.setattr(kro, "cancel_all_open_sells", lambda t, **kw: calls.append(("cxl", t, k.n["order_report"]))
                        or {"ok": True, "cancelled": []})
    monkeypatch.setattr(main, "_maybe_place_real_swing_exit", lambda c, s, reason=None: calls.append(("sell", s)) or (
        c.execute("DELETE FROM real_positions_swing WHERE symbol = ?", (s,)), c.commit()))
    out = main._swing_time_exit_sweep(db)
    assert [o["status"] for o in out] == ["sold", "sold", "sold"]
    assert k.n["holdings"] == 1 and k.n["positions"] == 1  # was 3 + 3
    assert k.n["order_report"] == 3  # one fresh book per row: re-read after the previous row's orders (was 6)
    assert [c[0] for c in calls] == ["cxl", "sell"] * 3


def test_b1994_book_reread_sees_a_sell_filled_after_the_previous_row(db, monkeypatch):
    """A row whose shares were sold (complete delivery sell) after the sweep started is netted from the re-read
    book: no double sell."""
    _in_session(monkeypatch)
    _add_swing(db, "AAA.NS")
    _add_swing(db, "BBB.NS")
    k = _Kotak(monkeypatch, {"AAA": 5, "BBB": 5})
    sold = []

    def _sell(c, s, reason=None):
        sold.append(s)
        # BBB's own SL fills at Kotak while AAA is being closed
        k.book.append({"trdSym": "BBB-EQ", "trnsTp": "S", "ordSt": "complete", "prod": "CNC", "fldQty": 5, "qty": 5,
                       "prcTp": "SL"})
        c.execute("DELETE FROM real_positions_swing WHERE symbol = ?", (s,))
        c.commit()

    monkeypatch.setattr(kro, "cancel_all_open_sells", lambda t, **kw: {"ok": True, "cancelled": []})
    monkeypatch.setattr(main, "_maybe_place_real_swing_exit", _sell)
    out = main._swing_time_exit_sweep(db)
    assert sold == ["AAA.NS"]
    assert [o["status"] for o in out] == ["sold", "not_held_at_kotak"]  # netted from the re-read book


def test_b1994_failed_holdings_read_is_retried_per_row(db, monkeypatch):
    _in_session(monkeypatch)
    _add_swing(db, "AAA.NS")
    _add_swing(db, "BBB.NS")
    k = _Kotak(monkeypatch, {"AAA": 5, "BBB": 5})
    n = {"h": 0}

    def _h():
        n["h"] += 1
        if n["h"] == 1:
            raise RuntimeError("timeout")
        return k._h()

    monkeypatch.setattr(kotak_neo, "holdings", _h)
    monkeypatch.setattr(kro, "cancel_all_open_sells", lambda t, **kw: {"ok": True, "cancelled": []})
    monkeypatch.setattr(main, "_maybe_place_real_swing_exit", lambda c, s, reason=None: (
        c.execute("DELETE FROM real_positions_swing WHERE symbol = ?", (s,)), c.commit()))
    out = main._swing_time_exit_sweep(db)
    assert [o["status"] for o in out] == ["deferred_holdings_unreadable", "sold"]


def test_b1994_breach_sweep_reads_nothing_when_no_row_is_breached(db, monkeypatch):
    _in_session(monkeypatch)
    _add_swing(db, "AAA.NS")
    k = _Kotak(monkeypatch, {"AAA": 5})
    monkeypatch.setattr(main, "_swing_entry_stop", lambda c, s: 90.0)
    monkeypatch.setattr(main, "_swing_peak_trail_level", lambda c, s: None)
    monkeypatch.setattr(main, "_swing_live_ltp", lambda s: 120.0)
    assert main._swing_entry_stop_breach_sweep(db) == []
    assert sum(k.n.values()) == 0


def test_b1994_breach_sweep_shares_one_snapshot(db, monkeypatch):
    _in_session(monkeypatch)
    _add_swing(db, "AAA.NS")
    _add_swing(db, "BBB.NS")
    k = _Kotak(monkeypatch, {"AAA": 5, "BBB": 5})
    monkeypatch.setattr(main, "_swing_entry_stop", lambda c, s: 90.0)
    monkeypatch.setattr(main, "_swing_peak_trail_level", lambda c, s: None)
    monkeypatch.setattr(main, "_swing_live_ltp", lambda s: 85.0)
    monkeypatch.setattr(main, "_ca_hold_suspected_gap", lambda *a, **kw: False)
    cxl = []
    monkeypatch.setattr(kro, "cancel_all_open_sells", lambda t, **kw: cxl.append((t, kw.get("exit_qty"))) or
                        {"ok": True, "cancelled": []})
    monkeypatch.setattr(main, "_maybe_place_real_swing_exit", lambda c, s, reason=None: None)
    assert main._swing_entry_stop_breach_sweep(db) == ["AAA.NS", "BBB.NS"]
    assert cxl == [("AAA-EQ", 5), ("BBB-EQ", 5)]
    assert k.n["holdings"] == 1 and k.n["positions"] == 1 and k.n["order_report"] == 2


def test_b1994_holdings_netting_identical_with_prefetched_responses(monkeypatch):
    k = _Kotak(monkeypatch, {"AAA": 5, "BBB": 3},
               book=[{"trdSym": "AAA-EQ", "trnsTp": "S", "ordSt": "complete", "prod": "CNC", "fldQty": 2, "qty": 2}])
    fresh = main._kotak_holdings_open_by_trdsym()
    pre = main._kotak_holdings_open_by_trdsym(k._h(), k._p(), k._o())
    assert fresh == pre
    assert main._kotak_holdings_open_by_trdsym(None, None, None) is None


# ---- B-1995 -------------------------------------------------------------------------------------------------------

@pytest.fixture
def sl_cache(monkeypatch):
    monkeypatch.setattr(main, "_SL_BOOK_BATCH", True)
    monkeypatch.setattr(main, "_SL_BOOK_CACHE", {"ts": 0.0, "status": None})
    return main._SL_BOOK_CACHE


def test_b1995_one_book_read_serves_every_row(monkeypatch, sl_cache):
    calls = []

    def _o(order_id=None):
        calls.append(order_id)
        return {"data": [{"nOrdNo": "1", "ordSt": "trigger pending"}, {"nOrdNo": "2", "ordSt": "rejected"},
                         {"nOrdNo": "3", "ordSt": "open"}]}

    monkeypatch.setattr(kotak_neo, "order_report", _o)
    assert [main._real_sl_order_is_live(i) for i in ("1", "2", "3")] == [True, False, True]
    assert calls == [None]


def test_b1995_id_missing_from_book_falls_back_to_per_id(monkeypatch, sl_cache):
    calls = []

    def _o(order_id=None):
        calls.append(order_id)
        if order_id is None:
            return {"data": [{"nOrdNo": "1", "ordSt": "trigger pending"}]}
        return {"data": [{"nOrdNo": order_id, "ordSt": "trigger pending"}]}

    monkeypatch.setattr(kotak_neo, "order_report", _o)
    assert main._real_sl_order_is_live("NEW") is True
    assert calls == [None, "NEW"]


def test_b1995_failed_batch_read_falls_back_and_is_not_dead(monkeypatch, sl_cache):
    calls = []

    def _o(order_id=None):
        calls.append(order_id)
        if order_id is None:
            raise RuntimeError("timeout")
        raise RuntimeError("timeout")

    monkeypatch.setattr(kotak_neo, "order_report", _o)
    assert main._real_sl_order_is_live("1") is None  # unknown, never "not live"
    assert main._real_sl_order_is_live("2") is None
    assert calls == [None, "1", "2"]  # the failed batch read is not retried per row inside the TTL


def test_b1995_cache_expires(monkeypatch, sl_cache):
    st = {"v": "trigger pending"}
    calls = []

    def _o(order_id=None):
        calls.append(order_id)
        return {"data": [{"nOrdNo": "1", "ordSt": st["v"]}]}

    monkeypatch.setattr(kotak_neo, "order_report", _o)
    assert main._real_sl_order_is_live("1") is True
    st["v"] = "rejected"
    sl_cache["ts"] = time.monotonic() - main._SL_BOOK_TTL_S - 1
    assert main._real_sl_order_is_live("1") is False
    assert calls == [None, None]


# ---- B-1996 -------------------------------------------------------------------------------------------------------

def test_b1996_get_live_tick_copies_one_entry(monkeypatch):
    monkeypatch.setattr(kotak_live_feed, "_live_ticks", {"A.NS": {"ltp": 10.0}, "B.NS": {"ltp": 20.0}})
    t = _REAL_GET_LIVE_TICK("A.NS")
    assert t == {"ltp": 10.0}
    t["ltp"] = 0
    assert kotak_live_feed._live_ticks["A.NS"]["ltp"] == 10.0
    assert _REAL_GET_LIVE_TICK("Z.NS") is None


def test_b1996_swing_live_ltp_uses_single_tick(monkeypatch):
    monkeypatch.setattr(kotak_live_feed, "get_live_tick", _REAL_GET_LIVE_TICK)
    monkeypatch.setattr(kotak_live_feed, "_live_ticks", {"A.NS": {"ltp": 12.5}})
    monkeypatch.setattr(kotak_live_feed, "get_live_ticks", lambda: pytest.fail("whole-dict copy used"))
    assert main._swing_live_ltp("A.NS") == 12.5
    assert main._swing_live_ltp("Z.NS") == 0.0


# ---- B-1997 -------------------------------------------------------------------------------------------------------

_IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _t(h, m, s=0, day=2):  # 2026-12-02 is a Wednesday
    return dt.datetime(2026, 12, day, h, m, s, tzinfo=_IST)


def test_b1997_done_today_arms_next_weekday():
    assert main._open_protect_next_arm(_t(9, 16)) == _t(9, 16)
    assert main._open_protect_next_arm(_t(9, 16), done_day=dt.date(2026, 12, 2)) == _t(9, 14, 55, day=3)
    assert main._open_protect_next_arm(_t(9, 16), done_day=dt.date(2026, 12, 1)) == _t(9, 16)  # yesterday's: no skip
    assert main._open_protect_next_arm(_t(8, 0), done_day=dt.date(2026, 12, 2)) == _t(9, 14, 55, day=3)


class _Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += dt.timedelta(seconds=s)


def test_b1997_successful_pass_runs_once_per_day(monkeypatch):
    monkeypatch.setattr(kotak_neo, "missing_credentials", lambda: False)
    clock = _Clock(_t(9, 14, 55))
    ran = []

    def run(now_fn, sleep):
        ran.append(now_fn())
        sleep(20)  # the pass covers everything by 09:15:15
        return {"ok": True}

    main._open_protect_loop(now_fn=clock, sleep=clock.sleep, rounds=3, run=run)
    assert [r.date() for r in ran] == [dt.date(2026, 12, 2), dt.date(2026, 12, 3), dt.date(2026, 12, 4)]


def test_b1997_failed_pass_retries_today(monkeypatch):
    monkeypatch.setattr(kotak_neo, "missing_credentials", lambda: False)
    clock = _Clock(_t(9, 14, 55))
    ran = []

    def run(now_fn, sleep):
        ran.append(now_fn())
        sleep(20)
        return {"ok": len(ran) >= 2}

    main._open_protect_loop(now_fn=clock, sleep=clock.sleep, rounds=3, run=run)
    assert ran[0].date() == ran[1].date() == dt.date(2026, 12, 2)  # partial pass retried the same day
    assert ran[2].date() == dt.date(2026, 12, 3)


# ---- B-1998 -------------------------------------------------------------------------------------------------------

def test_b1998_day_keyed_sets_drop_earlier_days():
    s = {("A.NS", "2026-12-14"), ("B.NS", "2026-12-14"), ("C.NS", "2026-12-15")}
    main._add_today_key(s, ("D.NS", "2026-12-15"))
    assert s == {("C.NS", "2026-12-15"), ("D.NS", "2026-12-15")}


def test_b1998_fno_fut_decided_pruned_at_rollover(monkeypatch):
    today = "2026-12-15"
    ts_today = int(dt.datetime(2026, 12, 15, 4, 0, tzinfo=dt.timezone.utc).timestamp())
    ts_old = int(dt.datetime(2026, 12, 10, 4, 0, tzinfo=dt.timezone.utc).timestamp())
    d = {("swing", "OPEN.NS", ts_old): "opened", ("swing", "GONE.NS", ts_old): "skipped_x",
         ("buy", "NEW.NS", ts_today): "skipped_y"}
    monkeypatch.setattr(main, "_FNO_FUT_DECIDED", d)
    monkeypatch.setattr(main, "_FNO_FUT_DECIDED_DAY", {"day": "2026-12-14"})
    main._fno_fut_prune_decided({("swing", "OPEN.NS", ts_old): {}}, today)
    assert set(d) == {("swing", "OPEN.NS", ts_old), ("buy", "NEW.NS", ts_today)}
    d[("swing", "GONE2.NS", ts_old)] = "x"
    main._fno_fut_prune_decided({}, today)  # same day: no second prune
    assert ("swing", "GONE2.NS", ts_old) in d


def test_b1998_report_send_respects_cap(monkeypatch):
    monkeypatch.setattr(kro, "_ORDER_REASONS", {})
    monkeypatch.setattr(kro, "_ORDER_REASONS_MAX", 10)
    monkeypatch.setattr(kro, "_SEND_SINK", None)
    for i in range(25):
        kro._report_send("sl", "test", "AAA-EQ", {"ok": True, "order_id": f"O{i}"})
    assert len(kro._ORDER_REASONS) == 10 and kro.order_reason("O24") and kro.order_reason("O0") is None


def test_b1998_order_reasons_cleared_at_ist_rollover(monkeypatch):
    monkeypatch.setattr(kro, "_ORDER_REASONS", {})
    monkeypatch.setattr(kro, "_ORDER_REASONS_DAY", {"day": None})
    monkeypatch.setattr(kro, "_ist_day", lambda: "2026-12-14")
    kro._note_rejected({"rejected_order_id": "OLD"}, "r-old")
    assert kro.order_reason("OLD") == "r-old"
    monkeypatch.setattr(kro, "_ist_day", lambda: "2026-12-15")
    kro._note_rejected({"rejected_order_id": "NEW"}, "r-new")
    assert kro.order_reason("OLD") is None and kro.order_reason("NEW") == "r-new"


def test_b1998_expired_rejection_windows_pruned_without_changing_reports(monkeypatch):
    sent = []
    monkeypatch.setattr(kro, "_SEND_SINK", sent.append)
    monkeypatch.setattr(kro, "_LAST_REJECTION", {("OLD-EQ", "sl", "x"): (time.time() - 10_000, 3)})
    res = {"ok": False, "rejected_order_id": "R1", "detail": "rejected: RMS margin"}
    kro._report_send("sl", "test", "AAA-EQ", res)
    kro._report_send("sl", "test", "AAA-EQ", res)
    assert ("OLD-EQ", "sl", "x") not in kro._LAST_REJECTION
    assert len(sent) == 2 and sent[1]["detail"].startswith("repeat #2")
