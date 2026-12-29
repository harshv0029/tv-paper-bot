"""B-2252: the real side of the sold strangles. The made-up Kotak of the B-2191 tests drives the real modules."""
import datetime as dt
import importlib.util
import json
import os
import re
from contextlib import closing

import pytest

import fno_strangle_paper as P
import fo_directional as D
import fo_strangle_real as R
import kotak_real_fo_orders as KF
import main

_spec = importlib.util.spec_from_file_location("b2191_fake", os.path.join(os.path.dirname(__file__), "test_b2191_b2193_directional.py"))
_fake = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fake)
base_kotak = _fake.kotak

TAG = {v["kind"]: v["tag"] for v in P.variants()}
DAY, EXP = dt.date(2026, 12, 29), dt.date(2027, 1, 5)
SYM = {"C": "NIFTY27105C", "P": "NIFTY27105P", "N": "NIFTY27105N"}
LEG = {"C": ("CE", 25750.0), "P": ("PE", 25000.0), "N": ("PE", 25600.0)}


@pytest.fixture
def k(base_kotak, monkeypatch):
    k = base_kotak
    k.clock["now"] = dt.datetime(2026, 12, 29, 15, 2)
    k.ltp = {"C": 50.0, "P": 50.0, "N": 145.0}
    place = k.place_order

    def by_symbol(**kw):
        k.px = k.ltp[kw["trading_symbol"][-1]]
        return place(**kw)
    k.place_order = by_symbol
    k.cash, k.margin = 6_000_000.0, {"ok": True, "reqd_margin_inr": 160_000.0}
    monkeypatch.setattr(main, "_refresh_real_capital_cache", lambda: main._real_capital_cache.update(value=k.cash))
    monkeypatch.setattr(main, "_real_loss_budget", lambda c: {"ok": True, "real_pnl_today": 0.0, "left_inr": 60_000.0})
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "is_trading_enabled", lambda c: True)
    monkeypatch.setattr(main, "_fno_ml_table_ready", lambda: True)
    monkeypatch.setattr(KF, "check_margin_affordable", lambda **kw: k.margin)
    names = {v: a for a, v in LEG.items()}

    def contract(u, ot, exp, strike):
        a = names[(ot, strike)]
        return {"underlying": u, "right": ot, "expiry": EXP.isoformat(), "strike": strike, "premium": k.ltp[a], "kotak_trading_symbol": SYM[a],
                "instrument_token": a, "exchange_segment": "nse_fo", "lot_size": 65}, None
    monkeypatch.setattr(main, "_fno_v6_real_contract", contract)
    monkeypatch.setattr(main, "_option_ltp", lambda r: k.ltp[str(r["instrument_token"])])
    with closing(main.get_db()) as c:
        c.execute("DELETE FROM strategy_viable_stack")
        c.execute("INSERT INTO strategy_viable_stack (names, label, created_at) VALUES ('[]', 'pfnet(1.23-99), min(30), maxhold(144)', 1)")
        c.commit()
    return k


def pleg(a, entry, **kw):
    ot, s = LEG[a]
    return dict({"contract": f"NIFTY {s:g} {ot} 05-Jan-2027", "side": -1, "option_type": ot, "strike": s, "expiry": "05-Jan-2027", "entry": entry,
                 "last": entry, "token": a, "seg": "nse_fo", "spot": 25400.0}, **kw)


def paper(kind="weekly", ts=None):
    import time
    with closing(main.get_db()) as c:
        main._fno_ml_open(c, main._fml.BY_TAG[TAG[kind]], "NIFTY", [pleg("C", 50.0), pleg("P", 50.0)], "t", ts or time.time(), str(DAY),
                          {"cycle": "W", "credit": 100.0})
        c.commit()


def update(sql, *a):
    with closing(main.get_db()) as c:
        c.execute(sql, a)
        c.commit()


def tick():
    with closing(main.get_db()) as c:
        D.sync_all(main, c)
        R.tick(main, c)


def log():
    with closing(main.get_db()) as c:
        return [(r["status"], r["detail"] or "") for r in c.execute("SELECT * FROM real_fo_trades ORDER BY id")]


def held(k):
    return {a: k.net(s) for a, s in SYM.items() if k.net(s)}


def test_opens_both_legs_each_with_a_stop(k):
    paper()
    tick()
    assert held(k) == {"C": -65, "P": -65}
    assert {s["trdSym"]: float(s["trgPrc"]) for s in k.stops()} == {SYM["C"]: 300.0, SYM["P"]: 300.0}   # 50 + 50 + 2 x 100
    with closing(main.get_db()) as c:
        assert D.reserved_inr(c) == pytest.approx(65 * (250 + 15))        # one strangle, not two single legs
    n = len(k.book)
    tick()
    assert len(k.book) == n                                               # never twice


@pytest.mark.parametrize("change,status", [
    ({"cash": 110_000.0}, "skipped_risk_over_1pct"), ({"cash": None}, "skipped_kotak_balance_unread"),
    ({"cash": 2_800_000.0, "margin": {"ok": True, "reqd_margin_inr": 800_000.0}}, "skipped_not_enough_money"),
    ({"margin": {"ok": False, "reqd_margin_inr": 160_000.0}}, "skipped_not_enough_money"), ({"margin": {"ok": False}}, "skipped_kotak_margin_unread")])
def test_any_limit_that_fails_sends_nothing_and_says_why(k, change, status):
    for a, v in change.items():
        setattr(k, a, v)
    paper()
    tick()
    assert k.book == [] and [s for s, _ in log()] == [status]
    tick()
    assert len(log()) == 1                                                # decided once


def test_risk_share_and_tranche_are_the_bots_own(k):
    import fo_choice
    assert (fo_choice.RISK_PCT, fo_choice.TRANCHES) == (main.REAL_RISK_PCT_MAX, main.CAPITAL_TRANCHES) == (1.0, 2)
    k.cash = 2_600_000.0                                                  # 2 x 100 x 65 = 13,000 plus slippage and charges is over 1% of 13 lakh
    paper()
    tick()
    assert k.book == [] and "limit Rs13,000" in log()[0][1]


def test_switches_loss_room_viability_and_age(k, monkeypatch):
    paper()
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: False)
    tick()
    assert k.book == [] and log() == []
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "_real_loss_budget", lambda c: {"ok": True, "real_pnl_today": None, "left_inr": None})
    tick()
    assert [s for s, _ in log()] == ["skipped_daily_loss_room"]
    update("DELETE FROM fno_ml_paper_trades")
    paper("monthly10")
    update("UPDATE strategy_viable_stack SET label = 'pfnet(2.0-99), min(30), maxhold(144)'")
    tick()
    assert log()[-1][0] == "skipped_strategy_not_viable"
    update("DELETE FROM fno_ml_paper_trades")
    n = len(log())
    paper("wcall_mput", ts=__import__("time").time() - 3600)              # opened before this process looked: not followed
    tick()
    assert k.book == [] and len(log()) == n


def test_second_strategy_never_doubles_the_same_contracts(k):
    paper("weekly")
    paper("weekly_monthly")
    tick()
    assert held(k) == {"C": -65, "P": -65} and log()[-1][0] == "skipped_same_contract_held"


def test_adjustment_books_the_cheap_leg_and_sells_the_new_one(k):
    paper()
    tick()
    k.ltp.update(C=150.0, P=45.0)
    legs = [pleg("C", 50.0, last=150.0), pleg("P", 50.0, last=45.0, out=True), pleg("N", 145.0)]
    update("UPDATE fno_ml_paper_trades SET legs = ?", json.dumps(legs))
    tick()
    assert held(k) == {"C": -65, "N": -65}
    st = {s["trdSym"]: float(s["trgPrc"]) for s in k.stops()}
    assert st[SYM["N"]] == 145 + 50 + 200 + 5                             # its premium, the other leg's, 2x the credit, the booked profit
    assert st[SYM["C"]] <= 300.0                                          # never moved away from the price


def test_refused_second_leg_closes_the_first(k):
    place = k.place_order

    def one_only(**kw):
        k.refuse = {("MKT", "S")} if kw["trading_symbol"] == SYM["P"] else set()
        return place(**kw)
    k.place_order = one_only
    paper()
    tick()
    assert held(k) == {} and k.stops() == [] and "failed" in {s for s, _ in log()}


def test_refused_stop_leaves_nothing_open(k):
    k.refuse = {("SL", "B")}
    paper()
    tick()
    assert held(k) == {} and k.stops() == []


def test_a_filled_stop_closes_the_other_leg(k):
    paper()
    tick()
    s = next(x for x in k.stops() if x["trdSym"] == SYM["C"])
    s.update(fldQty=s["qty"], avgPrc="300", ordSt="complete")
    tick()
    assert held(k) == {} and k.stops() == []


def test_follows_the_paper_exit(k):
    paper()
    tick()
    update("UPDATE fno_ml_paper_trades SET status = 'closed', close_reason = 'stop_2x_credit'")
    tick()
    assert held(k) == {} and k.stops() == []


def test_kept_overnight_with_the_stop_placed_again_and_out_on_expiry_day(k):
    paper()
    tick()
    k.next_day()
    k.clock["now"] = dt.datetime(2026, 12, 30, 9, 15)
    assert k.stops() == []                                                # the exchange cancelled them
    tick()
    assert held(k) == {"C": -65, "P": -65} and len(k.stops()) == 2
    k.next_day()
    k.clock["now"] = dt.datetime(2027, 1, 5, 15, 9)
    tick()
    assert len(held(k)) == 2
    k.clock["now"] = dt.datetime(2027, 1, 5, 15, 10)
    tick()
    assert held(k) == {} and k.stops() == []


def test_unreadable_kotak_sends_nothing(k):
    paper()
    tick()
    n = len(k.book)
    k.down = True
    update("UPDATE fno_ml_paper_trades SET status = 'closed'")
    tick()
    assert len(k.book) == n
    k.down = False
    tick()
    assert held(k) == {}


def test_other_sold_options_still_leave_the_same_day(k):
    r = {"state": "open", "kind": "option", "src": "view6", "day": "2026-12-28", "expiry": "2027-01-05"}
    assert "never kept overnight" in D._must_close(main, r)


def test_only_one_file_opens_real_strangles():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(root, "fno_strangle_paper.py")).read()
    assert not re.search(r"open_leg|close_leg|place_\w*order|close_market|open_market", src)
    assert open(os.path.join(root, "main.py")).read().count("fo_strangle_real.tick(") == 1
