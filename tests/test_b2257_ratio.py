"""B-2257: ratio spreads (buy 1, sell 1, sell 3), the paper cells of View 7 and their real side on the made-up Kotak of the B-2191 tests."""
import datetime as dt
import importlib.util
import json
import math
import os
import re
import time
from contextlib import closing

import pytest

import fno_multileg as fml
import fno_ratio_paper as P
import fo_directional as D
import fo_ratio_real as R
import kotak_real_fo_orders as KF
import main

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("b2191_fake", os.path.join(ROOT, "tests", "test_b2191_b2193_directional.py"))
_fake = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fake)
base_kotak = _fake.kotak
VAR = {v["kind"]: v for v in P.variants()}
EXP, D3, D4 = dt.date(2027, 1, 5), dt.date(2026, 12, 31), dt.date(2026, 12, 30)


# ------------------------------------------------------------------------------------------------------------------ paper
@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "r.db"))
    main.init_db()
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda **k: None)
    st = {"spot": 25300.0, "now": dt.datetime(2026, 12, 31, 15, 2), "vol": 65 * 500, "dead": set()}
    rows = [(e, float(k), cp, f"{e:%y%m%d}{k}{cp}", 65) for e in (EXP, dt.date(2027, 1, 12)) for k in range(23500, 27050, 50) for cp in ("CE", "PE")]
    by = {r[3]: r for r in rows}

    def quotes(tokens, seg):
        out = {}
        for t in tokens:
            e, k, cp = by[t][:3]
            out[t] = {} if t in st["dead"] else {"ltp": max(0.05, round(P.bs(st["spot"], k, P.years_left(st["now"], e), 0.13, cp), 2)), "last_volume": st["vol"]}
        return out
    monkeypatch.setattr(main, "_fno_kotak_contracts", lambda u: (rows, None) if u == "NIFTY" else ([], None))
    monkeypatch.setattr(main, "_FNO_KOTAK_CONTRACTS", {"NIFTY": {"segment": "nse_fo", "rows": rows}})
    monkeypatch.setattr(main, "_fno_kotak_spot", lambda u: (st["spot"], 0.0))
    monkeypatch.setattr(main, "_fno_kotak_quote_rows", quotes)
    return st


def run(st, now=None):
    st["now"] = now or st["now"]
    with closing(main.get_db()) as c:
        return P.tick(main, c, now=st["now"], now_ts=1.8e9 + st["now"].timestamp() % 1e6, force=True)


def prow(kind):
    with closing(main.get_db()) as c:
        return [dict(r) for r in c.execute("SELECT * FROM fno_ml_paper_trades WHERE tag = ? ORDER BY id", (VAR[kind]["tag"],))]


def test_breakeven_is_the_one_of_the_commentary():
    legs = [{"option_type": "CE", "strike": k, "side": s, "entry": p} for k, s, p in ((25300, 1, 150.6), (25450, -1, 90.0), (25700, -3, 30.0))]
    assert P.breakeven(legs) == pytest.approx(25760, abs=1)               # net credit 29.4: the told max profit 11,662 on 65
    assert P.reached(legs, 25760, 25761) and not P.reached(legs, 25760, 25759)
    puts = [{"option_type": "PE", "strike": k, "side": s, "entry": p} for k, s, p in ((25000, 1, 60.0), (24850, -1, 40.0), (24600, -3, 15.0))]
    assert P.breakeven(puts) == pytest.approx(24600 - (150 + 25) / 3, abs=0.01) and P.reached(puts, 24541.67, 24541)
    assert P.breakeven([dict(legs[0], entry=500.0)] + legs[1:]) is None


def test_price_at_returns_the_premium_at_the_same_index():
    for cp in ("CE", "PE"):
        assert P.price_at(25300, 25300, 25450, 5 / 365, 80.0, cp) == pytest.approx(80.0 if cp == "CE" else 150.0, abs=71)
        assert P.price_at(25300, 25300, 25300, 5 / 365, 100.0, cp) == pytest.approx(100.0, abs=0.01)


def test_enters_three_sessions_before_expiry_once(env):
    assert run(env, dt.datetime(2026, 12, 30, 15, 2)) == [] and run(env, dt.datetime(2026, 12, 31, 14, 59)) == []
    run(env, dt.datetime(2026, 12, 31, 15, 1))
    run(env, dt.datetime(2026, 12, 31, 15, 3))
    p, c = prow("put3"), prow("call_nifty3")
    assert len(p) == len(c) == 1 and prow("call_sensex4") == []
    assert [(x["side"], x["option_type"], x["strike"]) for x in json.loads(p[0]["legs"])] == [(1, "PE", 25050.0), (-1, "PE", 24900.0), (-3, "PE", 24650.0)]
    assert [(x["side"], x["strike"]) for x in json.loads(c[0]["legs"])] == [(1, 25300.0), (-1, 25450.0), (-3, 25700.0)]
    legs = json.loads(c[0]["legs"])
    assert c[0]["entry_value"] == pytest.approx(legs[0]["entry"] - legs[1]["entry"] - 3 * legs[2]["entry"], abs=1e-3)
    assert fml.cost_pts(legs) == pytest.approx(0.008 * (legs[0]["entry"] + legs[1]["entry"] + 3 * legs[2]["entry"]), abs=1e-3)


def test_leaves_at_the_breakeven_and_not_before(env):
    run(env)
    be = json.loads(prow("call_nifty3")[0]["entry_meta"])["breakeven"]
    env["spot"] = be - 5
    run(env, dt.datetime(2027, 1, 1, 11, 0))
    assert prow("call_nifty3")[0]["status"] == "open"
    env["spot"] = be + 1
    run(env, dt.datetime(2027, 1, 1, 11, 1))
    r = prow("call_nifty3")[0]
    assert (r["status"], r["close_reason"]) == ("closed", "index_at_breakeven") and r["net_pts"] < 0
    assert prow("put3")[0]["status"] == "open"


def test_expiry_day_exit_and_day_rules_skip_it(env):
    run(env)
    with closing(main.get_db()) as c:
        assert c.execute("SELECT COUNT(*) FROM fno_ml_paper_trades WHERE status = 'open' AND structure NOT IN ('sstrang', 'ratio3', 'osale')").fetchone()[0] == 0
    run(env, dt.datetime(2027, 1, 5, 15, 9))
    assert prow("put3")[0]["status"] == "open"
    run(env, dt.datetime(2027, 1, 5, 15, 10))
    r = prow("put3")[0]
    assert r["close_reason"] == "expiry_day_1510" and r["net_pct"] is not None


def test_no_trade_and_no_quote_are_said(env):
    env["vol"] = 65
    run(env)
    assert prow("put3") == []
    env["vol"] = 65 * 500
    run(env)
    env["dead"].add(json.loads(prow("put3")[0]["legs"])[2]["token"])
    env["spot"] = 20000.0
    run(env, dt.datetime(2027, 1, 1, 11, 0))
    assert prow("put3")[0]["status"] == "open"


# ------------------------------------------------------------------------------------------------------------------- real
SYM = {"A": "NIFTY27105A", "B": "NIFTY27105B", "C": "NIFTY27105C"}
STRIKE = {"A": 25050.0, "B": 24900.0, "C": 24650.0}
LOTS = {"A": 1, "B": -1, "C": -3}


@pytest.fixture
def k(base_kotak, monkeypatch):
    k = base_kotak
    k.clock["now"] = dt.datetime(2026, 12, 31, 15, 2)
    k.ltp, k.spot = {"A": 70.0, "B": 45.0, "C": 20.0}, 25300.0
    place = k.place_order

    def by_symbol(**kw):
        k.px = k.ltp[kw["trading_symbol"][-1]]
        return place(**kw)
    k.place_order = by_symbol
    k.cash, k.margin = 9_000_000.0, {"ok": True, "reqd_margin_inr": 260_000.0}
    monkeypatch.setattr(main, "_refresh_real_capital_cache", lambda: main._real_capital_cache.update(value=k.cash))
    monkeypatch.setattr(main, "_real_loss_budget", lambda c: {"ok": True, "real_pnl_today": 0.0, "left_inr": 90_000.0})
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "is_trading_enabled", lambda c: True)
    monkeypatch.setattr(main, "_fno_ml_table_ready", lambda: True)
    monkeypatch.setattr(main, "_fno_kotak_spot", lambda u: (k.spot, 0.0))
    monkeypatch.setattr(KF, "check_margin_affordable", lambda **kw: k.asked.append(kw["quantity"]) or k.margin)
    k.asked = []
    names = {v: a for a, v in STRIKE.items()}
    monkeypatch.setattr(main, "_fno_v6_real_contract", lambda u, ot, exp, s: ({
        "underlying": u, "right": ot, "expiry": EXP.isoformat(), "strike": s, "premium": k.ltp[names[s]], "kotak_trading_symbol": SYM[names[s]],
        "instrument_token": names[s], "exchange_segment": "nse_fo", "lot_size": 65}, None))
    monkeypatch.setattr(main, "_option_ltp", lambda r: k.ltp[str(r["instrument_token"])])
    with closing(main.get_db()) as c:
        c.execute("DELETE FROM strategy_viable_stack")
        c.execute("INSERT INTO strategy_viable_stack (names, label, created_at) VALUES ('[]', 'pfnet(1.23-99), min(30), maxhold(144)', 1)")
        c.commit()
    return k


def paper(kind="put3", ts=None):
    legs = [{"contract": f"NIFTY {STRIKE[a]:g} PE 05-Jan-2027", "side": LOTS[a], "option_type": "PE", "strike": STRIKE[a], "expiry": "05-Jan-2027",
             "entry": e, "last": e, "token": a, "seg": "nse_fo", "spot": 25300.0} for a, e in (("A", 70.0), ("B", 45.0), ("C", 20.0))]
    with closing(main.get_db()) as c:
        main._fno_ml_open(c, fml.BY_TAG[VAR[kind]["tag"]], "NIFTY", legs, "t", ts or time.time(), "2026-12-31", {"breakeven": P.breakeven(legs)})
        c.commit()
    return P.breakeven(legs)


def sql(q, *a):
    with closing(main.get_db()) as c:
        c.execute(q, a)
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


def test_opens_the_set_each_leg_with_a_stop_the_bought_one_first(k):
    paper()
    tick()
    assert held(k) == {"A": 65, "B": -65, "C": -195}
    st = {s["trdSym"]: s for s in k.stops()}
    assert set(st) == set(SYM.values()) and [int(st[SYM[a]]["qty"]) for a in "ABC"] == [65, 65, 195]
    assert float(st[SYM["A"]]["trgPrc"]) == pytest.approx(7.0, abs=0.05) and float(st[SYM["C"]]["trgPrc"]) > 100   # its price near the money
    assert next(o for o in k.book if o["trdSym"] in SYM.values())["trdSym"] == SYM["A"] and k.asked == [65, 195]
    n = len(k.book)
    tick()
    assert len(k.book) == n


@pytest.mark.parametrize("change,status", [
    ({"cash": 110_000.0}, "skipped_risk_over_1pct"), ({"cash": None}, "skipped_kotak_balance_unread"),
    ({"margin": {"ok": True, "reqd_margin_inr": 2_300_000.0}}, "skipped_not_enough_money"), ({"spot": 20000.0}, "skipped_no_live_price"),
    ({"margin": {"ok": False, "reqd_margin_inr": 260_000.0}}, "skipped_not_enough_money"), ({"margin": {"ok": False}}, "skipped_kotak_margin_unread")])
def test_any_limit_that_fails_sends_nothing_and_says_why(k, change, status):
    for a, v in change.items():
        setattr(k, a, v)
    paper()
    tick()
    tick()
    assert k.book == [] and [s for s, _ in log()] == [status]


def test_switch_loss_room_viability_and_age(k, monkeypatch):
    paper(ts=time.time() - 3600)
    tick()
    assert log() == []
    sql("DELETE FROM fno_ml_paper_trades")
    paper()
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: False)
    tick()
    assert k.book == [] and log() == []
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "_real_loss_budget", lambda c: {"ok": True, "real_pnl_today": None})
    tick()
    assert log()[-1][0] == "skipped_daily_loss_room"
    sql("DELETE FROM fno_ml_paper_trades")
    paper("call_nifty3")
    sql("UPDATE strategy_viable_stack SET label = 'pfnet(2.0-99), min(30), maxhold(144)'")
    tick()
    assert log()[-1][0] == "skipped_strategy_not_viable" and k.book == []


@pytest.mark.parametrize("bad", ["B", "C"])
def test_a_refused_leg_closes_what_is_open(k, bad):
    place = k.place_order

    def refuse(**kw):
        k.refuse = {("MKT", "S")} if kw["trading_symbol"] == SYM[bad] else set()
        return place(**kw)
    k.place_order = refuse
    paper()
    tick()
    assert held(k) == {} and k.stops() == [] and "failed" in {s for s, _ in log()}


def test_index_at_the_breakeven_closes_all_sold_legs_first(k):
    be = paper()
    tick()
    k.spot = be + 1
    n = len(k.book)
    tick()
    assert len(held(k)) == 3
    k.spot = be - 1
    tick()
    out = [o["trdSym"] for o in k.book[n:] if o["trdSym"] in SYM.values()]
    assert held(k) == {} and k.stops() == [] and out[-1] == SYM["A"]


def test_a_filled_stop_or_the_paper_exit_closes_the_rest(k):
    paper()
    tick()
    s = next(x for x in k.stops() if x["trdSym"] == SYM["C"])
    s.update(fldQty=s["qty"], avgPrc="110", ordSt="complete")
    tick()
    assert held(k) == {} and k.stops() == []


def test_follows_the_paper_exit_and_keeps_overnight(k):
    paper()
    tick()
    k.next_day()
    k.clock["now"] = dt.datetime(2027, 1, 1, 9, 15)
    tick()
    assert len(held(k)) == 3 and len(k.stops()) == 3
    sql("UPDATE fno_ml_paper_trades SET status = 'closed', close_reason = 'index_at_breakeven'")
    tick()
    assert held(k) == {} and k.stops() == []


def test_out_on_expiry_day_whatever_the_paper_says(k):
    paper()
    tick()
    k.next_day()
    k.clock["now"] = dt.datetime(2027, 1, 5, 15, 10)
    tick()
    assert held(k) == {}


def test_unreadable_kotak_sends_nothing(k):
    paper()
    tick()
    n, k.down = len(k.book), True
    sql("UPDATE fno_ml_paper_trades SET status = 'closed'")
    tick()
    assert len(k.book) == n
    k.down = False
    tick()
    tick()
    assert held(k) == {}


def test_only_the_real_file_sends_orders():
    src = open(os.path.join(ROOT, "fno_ratio_paper.py")).read()
    assert not re.search(r"open_leg|close_leg|place_\w*order|close_market|open_market", src) and math.isfinite(R.LONG_STOP)
    assert open(os.path.join(ROOT, "main.py")).read().count("fo_ratio_real.tick(") == 1
