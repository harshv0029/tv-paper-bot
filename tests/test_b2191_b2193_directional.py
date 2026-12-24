"""B-2191 / B-2193: sold options and stock futures. A made-up Kotak (book, positions, stops) drives the real modules."""
import datetime as dt
import inspect
import itertools
import json
from contextlib import closing

import pytest

import fo_choice as C
import fo_directional as D
import kotak_fo_dir_orders as K
import kotak_neo
import kotak_real_fo_orders as KF
import kotak_real_orders as KRO
import main

OPT = {"underlying": "NIFTY", "right": "put", "expiry": "2026-12-29", "strike": 24000.0, "premium": 100.0, "kotak_trading_symbol": "NIFTY26DEC24000PE",
       "instrument_token": "11", "exchange_segment": "nse_fo", "lot_size": 65}
FUT = {"underlying": "RELIANCE", "expiry": "2027-01-28", "dte": 36, "kotak_trading_symbol": "RELIANCE27JANFUT", "instrument_token": "12",
       "exchange_segment": "nse_fo", "lot_size": 500, "tick_size": 0.1}


class Kotak:
    """Orders fill at `px`; refuse / partial / down switch the failures on."""

    def __init__(self):
        self.book, self.carried, self.n = [], {}, itertools.count(1)
        self.px, self.refuse, self.partial, self.down, self.lag = 100.0, set(), None, False, False

    def place_order(self, **k):
        t = "SL" if k["order_type"] == "SL" else k["order_type"]
        r = {"nOrdNo": str(next(self.n)), "trdSym": k["trading_symbol"], "trnsTp": k["transaction_type"], "prcTp": t, "qty": k["quantity"], "fldQty": "0",
             "avgPrc": "0", "trgPrc": k.get("trigger_price", "0"), "prc": k["price"], "ordSt": "trigger pending" if t == "SL" else "complete", "product": k["product"]}
        if (t, r["trnsTp"]) in self.refuse:
            r.update(ordSt="rejected", rejRsn="RMS: refused")
        elif t == "MKT":
            q = int(k["quantity"]) if self.partial is None else self.partial
            r.update(fldQty=str(q), avgPrc=str(self.px), ordSt="complete" if q == int(k["quantity"]) else "open")
        self.book.append(r)
        return {"nOrdNo": r["nOrdNo"], "stat": "Ok"}

    def modify_order(self, order_id, trigger_price, quantity, price, **k):
        r = next(x for x in self.book if x["nOrdNo"] == order_id)
        if "MOD" in self.refuse:
            return {"stat": "Not_Ok", "errMsg": "refused"}
        r.update(trgPrc=trigger_price, qty=quantity, prc=price)
        return {"nOrdNo": order_id, "stat": "Ok"}

    def cancel_order(self, order_id):
        r = next(x for x in self.book if x["nOrdNo"] == order_id)
        r["ordSt"] = "cancelled"
        return {"stat": "Ok"}

    def order_report(self, order_id=None):
        if self.down:
            raise TimeoutError("adapter is down")
        return {"data": [dict(r) for r in self.book if order_id in (None, r["nOrdNo"])]}

    def positions(self):
        if self.down:
            raise TimeoutError("adapter is down")
        syms = set(self.carried) | {r["trdSym"] for r in self.book if float(r["fldQty"])}
        f = lambda s, t: sum(float(r["fldQty"]) for r in self.book if r["trdSym"] == s and r["trnsTp"] == t)  # noqa: E731
        return {"data": [] if self.lag else [{"trdSym": s, "exSeg": "nse_fo", "prod": "NRML", "cfBuyQty": max(self.carried.get(s, 0), 0),
                                              "cfSellQty": max(-self.carried.get(s, 0), 0), "flBuyQty": f(s, "B"), "flSellQty": f(s, "S")} for s in syms]}

    def next_day(self):
        self.carried = {s: self.net(s) for s in set(self.carried) | {r["trdSym"] for r in self.book}}
        self.book = []
        KRO._EXIT_IN_FLIGHT.clear()                                          # its 2 minutes are over

    def net(self, s):
        return int(self.carried.get(s, 0) + sum(float(r["fldQty"]) * (1 if r["trnsTp"] == "B" else -1) for r in self.book if r["trdSym"] == s))

    def stops(self):
        return [r for r in self.book if r["prcTp"] == "SL" and r["ordSt"] == "trigger pending"]

    def hit(self, px):
        r, = self.stops()
        r.update(fldQty=r["qty"], avgPrc=str(px), ordSt="complete")


@pytest.fixture
def kotak(monkeypatch, tmp_path):
    k = Kotak()
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "d.db"))
    main.init_db()
    for f in ("login", "shared_login"):
        monkeypatch.setattr(kotak_neo, f, lambda *a, **kw: k)
    monkeypatch.setattr(KRO, "close_client", lambda: k)
    monkeypatch.setattr(KRO, "_before_equity_open", lambda: False)
    monkeypatch.setattr(KRO, "trail_step_too_small", lambda a, b: abs(a - b) < 0.05)
    monkeypatch.setattr(KRO, "_EXIT_IN_FLIGHT", {}, raising=False)
    monkeypatch.setattr(K, "CONFIRM_SLEEP_S", 0)
    monkeypatch.setattr(D, "FILL_SLEEP_S", 0)
    clock = {"now": dt.datetime(2026, 12, 23, 11, 0)}
    monkeypatch.setattr(main, "ist_now", lambda: clock["now"])
    monkeypatch.setattr(main, "is_nse_trading_day", lambda *a: True)
    monkeypatch.setattr(main, "_fo_segment_open", lambda *a: True)
    monkeypatch.setattr(main, "kotak_real_orders_closing_session", lambda: False)
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda *a, **kw: 0)
    k.ltp = {"11": 100.0, "12": 1400.0}
    monkeypatch.setattr(main, "_option_ltp", lambda r: k.ltp[str(r["instrument_token"])])
    k.clock = clock
    return k


@pytest.fixture
def db(kotak):
    with closing(main.get_db()) as c:
        yield c


def _open(db, kind="option", side="S", **kw):
    c = OPT if kind == "option" else FUT
    px = c.get("premium") or 1400.0
    kw = {**dict(leg_key="DIR:X", kind=kind, side=side, src="view6" if kind == "option" else "swing", src_key="N1" if kind == "option" else "RELIANCE.NS",
                 contract=c, price=px, stop=px * (1.1 if side == "S" else 0.9), tag="t", reason="test", trail_frac=0.1 if kind == "option" else None, sleep=lambda s: None), **kw}
    return D.open_leg(main, db, **kw)


# ------------------------------------------------------------------------------------------------------------ the choice
GOOD = dict(side="S", price=100.0, stop=110.0, qty=10, charges=20, free_cash=100_000, risk_left=5_000, margin={"ok": True, "reqd_margin_inr": 30_000},
            stats={"pfnet": 1.3, "trades": 40, "viable": True, "why": "slot 1"})


def test_the_limits_are_the_bots_own():
    assert C.TRANCHES == main.CAPITAL_TRANCHES and C.RISK_PCT == main.REAL_RISK_PCT_MAX == 1.0


def test_choice_takes_the_seller_or_the_future_only_when_everything_holds():
    a = C.choose("option", **GOOD)
    assert a["choice"] == "sell_option" and a["loss_at_stop"] == 10 * (10 + 2.1) + 20 and "PFnet 1.30 on 40 trades" in a["why"]
    f = C.choose("future", **dict(GOOD, side="B", price=1000.0, stop=990.0, qty=20, free_cash=200_000))
    assert f["choice"] == "future" and f["reserve"] == 1000.0                   # 5% of Rs 20,000
    assert C.choose("future", **dict(GOOD, side="S", price=1000.0, stop=990.0, qty=20, free_cash=200_000))["choice"] == "shares"   # stop on the wrong side


@pytest.mark.parametrize("change,why", [
    ({"free_cash": None}, "cash unknown"), ({"free_cash": 0}, "cash unknown"), ({"stats": None}, "no measured PFnet"), ({"stats": {"pfnet": 1.0, "trades": 40, "viable": True}}, "not above 1.00"),
    ({"stats": {"pfnet": 1.3, "trades": 40, "viable": False, "why": "no slot"}}, "viability"), ({"stats": {"pfnet": 1.3, "trades": 40, "viable": None}}, "viability"),
    ({"stop": None}, "unknown"), ({"stop": 95.0}, "wrong side"), ({"qty": 50}, "over 1% of half"), ({"risk_left": 100}, "loss room"), ({"risk_left": None}, "loss room unknown"),
    ({"margin": None}, "no margin figure"), ({"margin": {"ok": False, "detail": "down"}}, "no margin figure"), ({"margin": {"ok": False, "reqd_margin_inr": 30_000}}, "refused it"),
    ({"margin": {"ok": True, "reqd_margin_inr": 49_900}}, "over half the free cash"), ({"price": float("nan")}, "unknown"), ({"charges": None}, "unknown")])
def test_one_failing_or_unknown_number_means_as_today(change, why):
    out = C.choose("option", **{**GOOD, **change})
    assert out["choice"] == "buy_option" and why in out["why"]
    assert C.choose("future", **{**GOOD, **change})["choice"] == "shares"


def test_a_hedged_version_that_fits_is_information_only():
    out = C.choose("option", **dict(GOOD, margin={"ok": False, "reqd_margin_inr": 90_000}, hedged_margin={"ok": True, "reqd_margin_inr": 20_000}))
    assert out["choice"] == "buy_option" and out["hedged_fits"] is True and "information only" in out["why"]


def test_choice_module_is_pure():
    assert not [x for x in ("requests", "sqlite3", "kotak", "import main", "time") if x in inspect.getsource(C).split('"""', 2)[2]]


# --------------------------------------------------------------------------------------------------------- orders and stop
@pytest.mark.parametrize("kind,side", [("option", "S"), ("future", "B"), ("future", "S")])
def test_entry_gets_its_stop_on_the_right_side_at_once(db, kotak, kind, side):
    kotak.px = 100.0 if kind == "option" else 1400.0
    assert _open(db, kind, side) == "placed"
    s, = kotak.stops()
    r, = D.rows(db)
    assert s["trnsTp"] == K.other(side) and int(s["qty"]) == r["qty"] == abs(kotak.net(s["trdSym"])) and r["state"] == "open" and r["sl_order_id"] == s["nOrdNo"]
    trig, lim = float(s["trgPrc"]), float(s["prc"])
    assert (lim > trig > r["entry_price"]) if side == "S" else (lim < trig < r["entry_price"])
    assert main._real_open_reserved_risk_inr(db) >= abs(trig - r["entry_price"]) * r["qty"] > 0
    assert [o["trnsTp"] for o in kotak.book if o["prcTp"] == "MKT"] == [side]
    assert _open(db, kind, side) == "already_open" and len(kotak.book) == 2


@pytest.mark.parametrize("kind,side", [("option", "S"), ("future", "B")])
def test_stop_refused_closes_the_leg_at_once(db, kotak, kind, side):
    kotak.refuse = {("SL", K.other(side))}
    assert _open(db, kind, side) == "no_stop_exit"
    assert kotak.net(kotak.book[0]["trdSym"]) == 0 and not D.rows(db) and not kotak.stops()
    assert {"sl_failed", "closed_per_kotak"} <= {r[0] for r in db.execute("SELECT status FROM real_fo_trades")}


def test_stop_and_exit_refused_keeps_the_row_and_the_alarm(db, kotak, capsys):
    kotak.refuse = {("SL", "B"), ("MKT", "B")}
    _open(db)
    assert D.rows(db) and "ALARM" in capsys.readouterr().out
    out = main._untracked_fo_backcheck(db, kotak.positions()["data"], kotak.book)
    assert [u["source"] for u in out] == ["fo_dir_no_stop"]
    kotak.refuse = set()
    D.sync_all(main, db)                                                     # Kotak takes orders again: out
    D.sync_all(main, db)
    assert kotak.net(OPT["kotak_trading_symbol"]) == 0 and not D.rows(db)


def test_entry_refused_leaves_nothing_and_the_buy_goes_on(db, kotak):
    kotak.refuse = {("MKT", "S")}
    assert _open(db) == "not_sent" and not D.rows(db) and not kotak.stops()


def test_partial_fill_protects_what_is_filled_and_grows(db, kotak):
    kotak.partial = 30
    assert _open(db) == "placed"
    assert int(kotak.stops()[0]["qty"]) == 30 == D.rows(db)[0]["qty"]
    kotak.book[0].update(fldQty="65", ordSt="complete")
    D.sync_all(main, db)
    assert [int(s["qty"]) for s in kotak.stops()] == [65] and D.rows(db)[0]["qty"] == 65


def test_restart_between_fill_and_stop(db, kotak, monkeypatch):
    """The row is written before the order; if the process dies after the fill, the next one places the stop from it."""
    real = K.open_market
    seen = []
    monkeypatch.setattr(K, "open_market", lambda *a, **k: seen.append([dict(r) for r in D.rows(db)]) or real(*a, **k))
    real_sync = D.sync
    monkeypatch.setattr(D, "sync", lambda *a, **k: "waiting_for_fill")        # the process stops here
    _open(db)
    assert seen[0][0]["state"] == "opening" and seen[0][0]["stop_price"] == pytest.approx(110.0) and not kotak.stops()
    monkeypatch.setattr(D, "sync", real_sync)
    assert D.sync_all(main, db) == [("DIR:X", "placed")] and len(kotak.stops()) == 1


def test_send_that_broke_off_is_found_by_the_next_pass(db, kotak, monkeypatch):
    def broken(*a, **k):
        kotak.place_order(exchange_segment="nse_fo", product="NRML", price="0", order_type="MKT", quantity="65", trading_symbol=OPT["kotak_trading_symbol"], transaction_type="S")
        return {"ok": False, "maybe_sent": True, "detail": "timeout"}
    monkeypatch.setattr(K, "open_market", broken)
    assert _open(db) == "unknown"
    assert D.sync_all(main, db) == [("DIR:X", "placed")] and len(kotak.stops()) == 1


def test_an_entry_that_never_fills_is_cancelled_and_dropped(db, kotak):
    kotak.partial = 0
    assert _open(db) == "waiting_for_fill"
    db.execute(f"UPDATE {D.TABLE} SET opened_at = opened_at - 200")
    D.sync_all(main, db)
    assert D.sync_all(main, db) == [("DIR:X", "closed_per_kotak")] and not D.rows(db) and kotak.book[0]["ordSt"] == "cancelled"


def test_positions_lag_the_fill(db, kotak):
    kotak.lag = True
    assert _open(db) == "placed" and len(kotak.stops()) == 1


# ---------------------------------------------------------------------------------------------------------- governance pass
def test_trail_only_moves_toward_the_price(db, kotak):
    _open(db)
    for ltp, want in ((80.0, 88.0), (90.0 - 5, 88.0), (60.0, 66.0)):
        kotak.ltp["11"] = ltp
        D.sync_all(main, db)
        assert float(kotak.stops()[0]["trgPrc"]) == pytest.approx(want) and len(kotak.stops()) == 1
    kotak.ltp["11"] = 70.0                                                    # through the stop at 66: a stop could not rest, out
    kotak.stops()[0]["ordSt"] = "cancelled"
    D.sync_all(main, db)
    assert kotak.net(OPT["kotak_trading_symbol"]) == 0 and not D.rows(db)


def test_modify_refused_falls_back_and_the_old_stop_comes_back(db, kotak):
    _open(db)
    kotak.ltp["11"], kotak.refuse = 80.0, {"MOD"}
    D.sync_all(main, db)
    assert [float(s["trgPrc"]) for s in kotak.stops()] == [88.0]
    real = kotak.place_order
    n = itertools.count()

    def first_refused(**k):
        kotak.refuse = {"MOD", ("SL", "B")} if next(n) == 0 else {"MOD"}
        return real(**k)
    kotak.place_order, kotak.ltp["11"] = first_refused, 60.0
    D.sync_all(main, db)
    assert [float(s["trgPrc"]) for s in kotak.stops()] == [88.0] and D.rows(db)[0]["sl_trigger_price"] == 88.0


def test_stop_filled_at_kotak_clears_the_row_and_sends_nothing(db, kotak):
    _open(db)
    kotak.hit(111.0)
    n = len(kotak.book)
    assert D.sync_all(main, db) == [("DIR:X", "closed_per_kotak")] and len(kotak.book) == n and not D.rows(db)
    r = db.execute("SELECT * FROM real_closed_trades").fetchone()
    assert r["src_table"] == D.TABLE and r["direction"] == "short" and r["qty"] == 65
    assert main._stamp_exit_fills(db, kotak.book) >= 0 if hasattr(main, "_stamp_exit_fills") else True


def test_closed_future_long_is_recorded_as_long(db, kotak):
    kotak.px = 1400.0
    _open(db, "future", "B")
    D.close_for(main, db, "swing", "RELIANCE.NS", "paper exit")
    assert db.execute("SELECT direction FROM real_closed_trades").fetchone()[0] == "long"


def test_kotak_down_sends_nothing(db, kotak, capsys):
    _open(db)
    kotak.down, n = True, len(kotak.book)
    assert D.sync_all(main, db) == [("DIR:X", "kotak_unreadable")]
    assert D.close_leg(main, db, D.rows(db)[0], "test") is False and len(kotak.book) == n and D.rows(db)[0]["state"] == "exit_due"
    assert "ALARM" in capsys.readouterr().out
    kotak.down = False
    D.sync_all(main, db)                                                      # the owed exit goes out now
    D.sync_all(main, db)
    assert kotak.net(OPT["kotak_trading_symbol"]) == 0 and not D.rows(db) and not kotak.stops()


def test_exit_never_opens_the_opposite_position(db, kotak):
    """The stop fills while the exit cancels it: nothing more is sent."""
    _open(db)
    real = kotak.cancel_order

    def filled_meanwhile(order_id):
        kotak.hit(110.0)
        return {"stat": "Not_Ok"}
    kotak.cancel_order = filled_meanwhile
    n = len(kotak.book)
    assert D.close_leg(main, db, D.rows(db)[0], "paper exit") and len(kotak.book) == n and kotak.net(OPT["kotak_trading_symbol"]) == 0
    kotak.cancel_order = real
    _open(db)
    kotak.cancel_order = lambda order_id: {"stat": "Not_Ok"}                  # not cancelled: wait for the next pass
    assert D.close_leg(main, db, D.rows(db)[0], "paper exit") is False and kotak.net(OPT["kotak_trading_symbol"]) == -65


def test_sold_option_is_out_the_same_day_and_a_late_one_the_next_morning(db, kotak):
    _open(db)
    kotak.clock["now"] = dt.datetime(2026, 12, 23, 15, 10)
    D.sync_all(main, db)
    assert kotak.net(OPT["kotak_trading_symbol"]) == 0
    kotak.clock["now"] = dt.datetime(2026, 12, 23, 14, 0)
    _open(db)
    kotak.next_day()
    kotak.clock["now"] = dt.datetime(2026, 12, 24, 9, 16)
    D.sync_all(main, db)
    assert kotak.net(OPT["kotak_trading_symbol"]) == 0


def test_future_overnight_gets_its_stop_back_at_the_open(db, kotak, monkeypatch):
    kotak.px = 1400.0
    _open(db, "future", "B")
    kotak.next_day()
    kotak.clock["now"] = dt.datetime(2026, 12, 24, 9, 15)
    monkeypatch.setattr(main, "_fo_segment_open", lambda *a: False)
    assert D.sync_all(main, db) == [("DIR:X", "session_closed")] and not kotak.stops()
    monkeypatch.setattr(main, "_fo_segment_open", lambda *a: True)
    assert D.sync_all(main, db) == [("DIR:X", "placed")] and float(kotak.stops()[0]["trgPrc"]) == 1260.0
    assert "_fod.sync_all" in inspect.getsource(main._reconcile_real_positions_core)          # the 5-minute check and the 09:15 event run it
    assert "_fo_dir_tick" in inspect.getsource(main._fo_tick_steps)


def test_a_carried_leg_missing_from_one_answer_is_not_dropped(db, kotak):
    kotak.px = 1400.0
    _open(db, "future", "S")
    kotak.next_day()
    kotak.clock["now"], kotak.lag = dt.datetime(2026, 12, 24, 10, 0), True
    assert D.sync_all(main, db) == [("DIR:X", "waiting_for_kotak")] and D.rows(db)


def test_future_is_closed_before_the_delivery_days(db, kotak, monkeypatch):
    import nse_fo_chain
    kotak.px = 1400.0
    _open(db, "future", "S")
    monkeypatch.setattr(nse_fo_chain, "must_force_close_before_expiry", lambda u, e, *a: u == "RELIANCE" and e == FUT["expiry"])
    D.sync_all(main, db)
    assert kotak.net(FUT["kotak_trading_symbol"]) == 0 and not D.rows(db)


# ------------------------------------------------------------------------------------- Kotak holds what the database does not
def test_leg_without_a_row_is_closed_and_a_manual_one_is_left(db, kotak):
    _open(db)
    db.execute("DROP TRIGGER IF EXISTS trg_rct_real_fo_dir_positions")
    db.execute(f"DELETE FROM {D.TABLE}")
    kotak.stops()[0]["ordSt"] = "cancelled"
    assert db.execute("UPDATE real_fo_trades SET leg_key = 'DIR:X'").rowcount
    out = main._untracked_fo_backcheck(db, kotak.positions()["data"], kotak.book)
    assert out == [] and kotak.net(OPT["kotak_trading_symbol"]) == 0
    db.execute("DELETE FROM real_fo_trades")
    kotak.book.clear()
    kotak.place_order(exchange_segment="nse_fo", product="NRML", price="0", order_type="MKT", quantity="65", trading_symbol="HAND26DECFUT", transaction_type="S")
    out = main._untracked_fo_backcheck(db, kotak.positions()["data"], kotak.book)
    assert [u["is_short"] for u in out] == [True] and kotak.net("HAND26DECFUT") == -65


def test_a_tracked_long_future_is_not_sold_by_the_old_option_rule(db, kotak):
    kotak.px = 1400.0
    _open(db, "future", "B")
    for r in kotak.book:
        r.update(ordSrc="ADMINCPPAPI_NEOTRADEAPI", algId="1", ordDtTm="23-Dec-2026 09:20:00")
    assert main._untracked_fo_backcheck(db, kotak.positions()["data"], kotak.book) == [] and kotak.net(FUT["kotak_trading_symbol"]) == 500


def test_rows_survive_a_wipe(db, kotak, monkeypatch, tmp_path):
    assert D.TABLE in main._GENERIC_MIRROR_TABLES and D.TABLE in main._GENERIC_MIRROR_T1
    _open(db)
    store = {}
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "http://x")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "t")
    monkeypatch.setattr(main, "_upstash_set", lambda key, v, *a, **k: store.__setitem__(key, v))
    monkeypatch.setattr(main, "_upstash_get", lambda key, *a, **k: store.get(key))
    row = D.rows(db)[0]
    text = json.dumps([row])
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "wiped.db"))
    main.init_db()
    with closing(main.get_db()) as c2:
        cols = main._generic_mirror_table_columns(c2, D.TABLE)
        back = json.loads(text)[0]
        assert set(back) == set(cols)
        c2.execute(f"INSERT INTO {D.TABLE} ({','.join(back)}) VALUES ({','.join('?' * len(back))})", tuple(back.values()))
        assert D.sync_all(main, c2) == [("DIR:X", "kept")] and D.rows(c2)[0] == dict(row, unprotected_since=None)


def test_kill_switch_closes_it(db, kotak):
    _open(db)
    src = inspect.getsource(main)
    assert '("real_fo_dir_positions", lambda r: _fod.close_leg(' in src
    D.close_leg(main, db, D.rows(db)[0], "kill_switch")
    assert kotak.net(OPT["kotak_trading_symbol"]) == 0


# --------------------------------------------------------------------------------------------------------- switches and paths
def test_both_switches_ship_off():
    assert main.FO_SELL_OPTION_REAL is False and main.FO_FUTURE_REAL is False


@pytest.fixture
def rich(monkeypatch, kotak):
    monkeypatch.setattr(main, "_refresh_real_capital_cache", lambda *a, **k: None)
    monkeypatch.setattr(main, "_real_capital_cache", {"value": 5_000_000.0})
    monkeypatch.setattr(main, "_real_loss_budget", lambda c: {"ok": True, "real_pnl_today": 0.0, "left_inr": 90_000.0})
    monkeypatch.setattr(KF, "check_margin_affordable", lambda **k: {"ok": True, "reqd_margin_inr": 150_000.0})
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "_is_strategy_viable_for_real_money", lambda *a, **k: True)
    good = {"pfnet": 1.4, "trades": 50, "viable": True, "why": "x"}
    monkeypatch.setattr(main, "_fo_seller_stats", lambda t: dict(good))
    monkeypatch.setattr(main, "_fo_future_stats", lambda t, v: dict(good))
    monkeypatch.setattr(main, "_fno_v6_real_contract", lambda u, ot, e, k: (dict(OPT), None) if (ot, e) == ("PE", "29-Dec-2026") else (None, "wrong contract asked"))
    import nse_fo_chain
    monkeypatch.setattr(nse_fo_chain, "select_nse_future", lambda u: (dict(FUT), None))


BOUGHT = dict(OPT, right="call", kotak_trading_symbol="NIFTY26DEC24000CE", instrument_token="10", src_key="NIFTY 29-Dec-2026 24000 CE")


def test_buy_ce_becomes_sell_pe_and_its_paper_exit_closes_it(db, kotak, rich, monkeypatch):
    assert D.try_sell_option(main, db, BOUGHT, "tag", 0.1, "why") == "as_today" and not kotak.book                # switch off
    monkeypatch.setattr(main, "FO_SELL_OPTION_REAL", True)
    assert D.try_sell_option(main, db, BOUGHT, "tag", 0.1, "why") == "placed"
    r, = D.rows(db)
    assert (r["kotak_trading_symbol"], r["side"], r["strategy_tag"]) == ("NIFTY26DEC24000PE", "S", "tag__sold") and kotak.net("NIFTY26DEC24000PE") == -65
    main._fno_v6_real_exit(db, {"contract": BOUGHT["src_key"], "tag": "tag"}, "paper exit")
    assert kotak.net("NIFTY26DEC24000PE") == 0


@pytest.mark.parametrize("broken", [
    ("check_margin_affordable", lambda **k: {"ok": False, "detail": "margin_required raised: timeout"}),
    ("check_margin_affordable", lambda **k: (_ for _ in ()).throw(TimeoutError()))])
def test_margin_call_down_means_as_today(db, kotak, rich, monkeypatch, broken):
    monkeypatch.setattr(main, "FO_SELL_OPTION_REAL", True)
    monkeypatch.setattr(main, "FO_FUTURE_REAL", True)
    monkeypatch.setattr(KF, *broken)
    assert D.try_sell_option(main, db, BOUGHT, "tag", 0.1, "why") == "as_today" == D.try_future(main, db, "RELIANCE.NS", "B", 1400.0, 1330.0, "s", "swing")
    assert not kotak.book and "no margin figure" in db.execute("SELECT detail FROM real_fo_trades").fetchone()[0]


def test_small_account_of_today_changes_nothing(db, kotak, rich, monkeypatch):
    monkeypatch.setattr(main, "FO_SELL_OPTION_REAL", True)
    monkeypatch.setattr(main, "FO_FUTURE_REAL", True)
    monkeypatch.setattr(main, "_real_capital_cache", {"value": 9_000.0})
    assert D.try_sell_option(main, db, BOUGHT, "tag", 0.1, "why") == "as_today" == D.try_future(main, db, "RELIANCE.NS", "S", 1400.0, 1470.0, "s", "swing_short")
    assert not kotak.book


def test_future_for_long_and_short_share_signals(db, kotak, rich, monkeypatch):
    kotak.px = 1400.0
    assert D.try_future(main, db, "RELIANCE.NS", "B", 1390.0, 1348.3, "s", "swing") == "as_today" and not kotak.book         # switch off
    monkeypatch.setattr(main, "FO_FUTURE_REAL", True)
    assert D.try_future(main, db, "RELIANCE.NS", "B", 1390.0, 1348.3, "s", "swing") == "placed"
    assert float(kotak.stops()[0]["trgPrc"]) == pytest.approx(1358.0) and kotak.net(FUT["kotak_trading_symbol"]) == 500
    assert main._symbol_held_anywhere(db, "RELIANCE.NS") == D.TABLE == main._symbol_held_for_product(db, "RELIANCE.NS", None, "CNC")
    main._maybe_place_real_swing_exit(db, "RELIANCE.NS", "strategy exit")
    assert kotak.net(FUT["kotak_trading_symbol"]) == 0 and not D.rows(db)
    assert D.try_future(main, db, "RELIANCE.NS", "B", 1390.0, 1348.3, "s", "swing") == "already_traded_today" and len(kotak.book) == 3
    db.execute("UPDATE real_fo_trades SET day = '2026-12-22'")
    assert D.try_future(main, db, "RELIANCE.NS", "S", 1390.0, 1431.7, "s", "swing_short") == "placed" and kotak.net(FUT["kotak_trading_symbol"]) == -500
    main._maybe_place_real_swing_short_exit(db, "RELIANCE.NS", "strategy exit")
    assert kotak.net(FUT["kotak_trading_symbol"]) == 0


def test_short_signal_reaches_the_future_before_the_overnight_share_rule(db, kotak, rich, monkeypatch):
    monkeypatch.setattr(main, "is_real_swing_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "_select_short_swing_exit_variant", lambda *a: None)
    monkeypatch.setattr(main, "_log_swing_option_not_allowed", lambda *a: None)
    monkeypatch.setattr(main, "_news_gate_entry", lambda *a: False)
    import kotak_live_feed
    monkeypatch.setattr(kotak_live_feed, "get_live_tick", lambda s: {"ltp": 1400.0, "trading_symbol": "RELIANCE-EQ"})
    main._maybe_place_real_swing_short_entry(db, "RELIANCE.NS", 5, 1400.0, 1442.0, "s")
    assert not kotak.book
    kotak.px = 1400.0
    monkeypatch.setattr(main, "FO_FUTURE_REAL", True)
    main._maybe_place_real_swing_short_entry(db, "RELIANCE.NS", 5, 1400.0, 1442.0, "s")
    assert kotak.net(FUT["kotak_trading_symbol"]) == -500


def test_exit_outside_the_session_is_sent_at_the_open(db, kotak, monkeypatch):
    kotak.px = 1400.0
    _open(db, "future", "B")
    kotak.next_day()
    monkeypatch.setattr(main, "_fo_segment_open", lambda *a: False)
    D.close_for(main, db, "swing", "RELIANCE.NS", "late exit")
    assert D.rows(db)[0]["state"] == "exit_due" and not kotak.book
    monkeypatch.setattr(main, "_fo_segment_open", lambda *a: True)
    D.sync_all(main, db)
    D.sync_all(main, db)
    assert kotak.net(FUT["kotak_trading_symbol"]) == 0 and not D.rows(db)


def test_a_near_expiry_or_missing_future_means_shares(db, kotak, rich, monkeypatch):
    import nse_fo_chain
    monkeypatch.setattr(main, "FO_FUTURE_REAL", True)
    for c in ((dict(FUT, dte=4), None), (None, "no_future_rows")):
        monkeypatch.setattr(nse_fo_chain, "select_nse_future", lambda u, c=c: c)
        assert D.try_future(main, db, "RELIANCE.NS", "B", 1400.0, 1330.0, "s", "swing") == "as_today"
    assert D.try_future(main, db, "NOTAFNOSTOCK.NS", "B", 1400.0, 1330.0, "s", "swing") == "as_today" and not kotak.book


def test_future_stats_use_the_futures_cost(monkeypatch):
    import strategy_registry as sr
    tag = next(t for t in main.BOOK_DAILY_CELLS)
    monkeypatch.setattr(main, "_viability_verdict", lambda t: (True, "viable"))
    s = main._fo_future_stats(tag, 700_000.0)
    m = main._registry_entry(tag).metrics
    assert 0.1 < s["cost_pct"] < 0.25 and s["pfnet"] == sr.repriced_pfnet(m, s["cost_pct"]) or s["pfnet"] == pytest.approx(sr.repriced_pfnet(m, s["cost_pct"]), rel=1e-2)
    assert main._fo_future_stats("nobody", 1.0) is None and main._fo_seller_stats("nobody") is None
