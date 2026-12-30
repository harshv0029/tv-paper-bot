"""B-2259: sold strangles on stock options, View 7's paper cell and its real side."""
import datetime as dt
import importlib.util
import json
import os
import re
import time
from contextlib import closing

import pytest

import fno_ratio_paper as RP
import fno_stkstrangle_paper as P
import fo_strangle_real as R
import main
import nse_fo_chain as chain

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("b2252_real", os.path.join(ROOT, "tests", "test_b2252_strangle_real.py"))
_b = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_b)
base_kotak, k = _b.base_kotak, _b.k
VAR = P.variants()[0]
EXP = dt.date(2027, 1, 25)                                      # 26-Jan is a holiday
IN, OUT = dt.datetime(2027, 1, 11, 15, 0), dt.datetime(2027, 1, 19, 15, 10)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "r.db"))
    main.init_db()
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda **kw: None)
    monkeypatch.setitem(main._FNO_ML_HEALTH, "last_error", None)
    monkeypatch.setattr(P, "NAMES", ("RELIANCE", "TCS"))
    monkeypatch.setattr(P, "_ST", {"last_ts": 0.0, "day": None, "ready": {}, "tried": {}})
    st = {"spot": {"RELIANCE": 1250.0, "TCS": 3000.0}, "now": IN, "vol": 100 * 500, "dead": set(), "px": {}, "news": {}, "loads": [], "asked": 0}
    by = {}

    def rows(u, option_type=None):
        st["loads"].append((u, option_type))
        out, s0 = [], {"RELIANCE": 1250, "TCS": 3000}[u]
        for e in (EXP, dt.date(2027, 2, 23)):
            for x in range(-25, 26):
                strike = s0 + x * s0 // 100
                t = f"{u}{e:%m}{strike}{option_type}"
                by[t] = (u, e, strike, option_type.upper())
                out.append({"pExpiryDate": e, "pOptionType": option_type.upper(), "dStrikePrice;": strike * 100.0, "pSymbol": t, "lLotSize": 500})
        return out, None

    def quotes(tokens, seg):
        st["asked"] += 1
        out = {}
        for t in tokens:
            u, e, s, cp = by[t]
            out[t] = {} if t in st["dead"] else {"last_volume": st["vol"], "ltp": st["px"].get(
                t, max(0.05, round(RP.bs(st["spot"][u], s, RP.years_left(st["now"], e), 0.25, cp.upper()), 2)))}
        return out
    monkeypatch.setattr(chain, "_fo_rows", rows)
    monkeypatch.setattr(chain, "_parse_expiry", lambda e: e)
    monkeypatch.setattr(main, "_fno_kotak_contracts", lambda u: ([(e, 1.0, "CE", "1", 65) for e in (dt.date(2027, 1, 12), dt.date(2027, 1, 19), EXP, dt.date(2027, 2, 23))], None))
    monkeypatch.setattr(main, "_fno_kotak_quote_rows", quotes)
    monkeypatch.setattr(main, "_news_live_ltp", lambda s, now_ts=None: st["spot"][s[:-3]])
    monkeypatch.setattr(main, "_news_blocks_entry", lambda s, d, **kw: st["news"].get((s, d)))
    return st


def run(st, now=None):
    st["now"] = now or st["now"]
    with closing(main.get_db()) as c:
        return P.tick(main, c, now=st["now"], now_ts=1.8e9 + st["now"].timestamp() % 1e7, force=True)


def rows():
    with closing(main.get_db()) as c:
        return [dict(r) for r in c.execute("SELECT * FROM fno_ml_paper_trades ORDER BY id")]


def one(u="RELIANCE"):
    r = [x for x in rows() if x["underlying"] == u][-1]
    return r, json.loads(r["legs"]), json.loads(r["entry_meta"])


def test_sells_equal_premiums_ten_sessions_before_expiry_once_a_stock(env):
    run(env, dt.datetime(2027, 1, 8, 15, 0))
    run(env, dt.datetime(2027, 1, 12, 15, 0))
    assert rows() == []
    run(env, IN)
    run(env, IN.replace(minute=2))
    assert sorted(r["underlying"] for r in rows()) == ["RELIANCE", "TCS"]
    r, legs, meta = one()
    assert {lg["option_type"] for lg in legs} == {"CE", "PE"} and all(lg["side"] == -1 and lg["expiry"] == "25-Jan-2027" for lg in legs)
    assert all(lg["entry"] == pytest.approx(2.5, rel=0.5) for lg in legs) and r["capital_pts"] == pytest.approx(0.2 * 1250)
    assert r["stop_value"] == pytest.approx(-3 * meta["credit"], abs=0.01) and main._FNO_ML_HEALTH["last_error"] is None


def test_contract_lists_are_read_two_stocks_a_pass_from_noon(env, monkeypatch):
    monkeypatch.setattr(P, "PRELOAD_PER_PASS", 1)
    run(env, IN.replace(hour=11, minute=59))
    assert env["loads"] == []
    run(env, IN.replace(hour=12))
    assert env["loads"] == [("RELIANCE", "ce"), ("RELIANCE", "pe")] and rows() == []
    run(env, IN.replace(hour=12, minute=1))
    run(env, IN.replace(hour=12, minute=2))
    assert len(env["loads"]) == 4 and env["asked"] == 0
    run(env, IN)
    assert len(env["loads"]) == 4 and len(rows()) == 2
    run(env, dt.datetime(2027, 1, 12, 12, 0))
    assert len(env["loads"]) == 4                                 # not an entry day: nothing is read


def test_time_budget_of_a_pass_and_untraded_strikes(env, monkeypatch):
    env["vol"] = 5 * 500
    run(env)
    assert rows() == []
    env["vol"] = 100 * 500
    monkeypatch.setattr(P, "PASS_BUDGET_S", -1)
    run(env)
    assert rows() == []


@pytest.mark.parametrize("side", ["long", "short"])
def test_confirmed_news_keeps_a_new_one_out_and_closes_an_open_one(env, side):
    env["news"] = {("TCS.NS", side): "order win"}
    run(env)
    assert [r["underlying"] for r in rows()] == ["RELIANCE"]
    env["news"] = {("RELIANCE.NS", side): "results"}
    run(env, dt.datetime(2027, 1, 12, 10, 0))
    r = one()[0]
    assert r["status"] == "closed" and r["close_reason"] == "news_exit: results"


def test_stop_at_twice_the_premium_and_never_on_a_missing_quote(env):
    run(env)
    _, legs, meta = one()
    a, b = legs[0]["token"], legs[1]["token"]
    env["px"] = {b: legs[1]["entry"], a: legs[0]["entry"] + 1.9 * meta["credit"]}
    run(env, dt.datetime(2027, 1, 12, 10, 0))
    assert one()[0]["status"] == "open"
    env["px"][a], env["dead"] = legs[0]["entry"] + 2.1 * meta["credit"], {b}
    run(env, dt.datetime(2027, 1, 12, 10, 1))
    assert one()[0]["status"] == "open"
    env["dead"] = set()
    run(env, dt.datetime(2027, 1, 12, 10, 2))
    assert one()[0]["close_reason"] == "stop_2x_credit"


def test_adjusts_once_a_day_in_the_last_half_hour(env):
    run(env)
    env["spot"]["RELIANCE"] = 1300.0
    _, legs, _ = one()
    ce, pe = (next(lg for lg in legs if lg["option_type"] == x) for x in ("CE", "PE"))
    env["px"] = {ce["token"]: 1.5 * ce["entry"], pe["token"]: 0.3 * pe["entry"], **{lg["token"]: lg["entry"] for lg in one("TCS")[1]}}
    n = len(env["loads"])
    run(env, dt.datetime(2027, 1, 12, 14, 0))
    assert len(one()[1]) == 2 and len(env["loads"]) == n
    run(env, dt.datetime(2027, 1, 12, 15, 1))
    r, legs, meta = one()
    assert len(legs) == 3 and meta["adjusts"] == 1 and [lg.get("out") for lg in legs].count(True) == 1 and len(env["loads"]) == n + 2
    assert legs[2]["option_type"] == "PE" and legs[2]["entry"] == pytest.approx(1.5 * ce["entry"], rel=0.6)
    env["px"][legs[2]["token"]] = 0.2
    run(env, dt.datetime(2027, 1, 12, 15, 3))
    assert one()[2]["adjusts"] == 1


def test_out_four_sessions_before_expiry_and_late_after_a_missed_day(env):
    run(env)
    env["px"] = {lg["token"]: lg["entry"] for u in ("RELIANCE", "TCS") for lg in one(u)[1]}
    run(env, OUT.replace(minute=9))
    assert one()[0]["status"] == "open"
    run(env, OUT)
    r = one()[0]
    assert r["status"] == "closed" and r["close_reason"] == "out_4_sessions_before_expiry" and r["net_pts"] < 0
    assert P.leave_now(main, dt.date(2027, 1, 20), EXP, 9 * 60 + 16) and not P.leave_now(main, dt.date(2027, 1, 18), EXP, 15 * 60 + 29)


def test_never_raises(env, monkeypatch):
    monkeypatch.setattr(main, "_fno_kotak_contracts", lambda u: 1 / 0)
    assert run(env) == [] and "stock strangles" in main._FNO_ML_HEALTH["last_error"]


# ------------------------------------------------------------------------------------------------------------------- real side
def spaper(k):
    with closing(main.get_db()) as c:
        main._fno_ml_open(c, VAR, "RELIANCE", [_b.pleg("C", 50.0), _b.pleg("P", 50.0)], "t", time.time(), "2027-01-11", {"credit": 100.0})
        c.commit()


def test_real_side_sells_in_its_own_window_with_both_stops(k, monkeypatch):
    assert set(R.KIND) >= {VAR["tag"]} and R.STATS[P.KIND][0] > 1
    k.clock["now"] = dt.datetime(2026, 12, 29, 14, 40)
    spaper(k)
    _b.tick()
    assert _b.held(k) == {}
    k.clock["now"] = dt.datetime(2026, 12, 29, 14, 46)
    _b.tick()
    assert _b.held(k) == {"C": -65, "P": -65} and len(k.stops()) == 2


def test_index_strangles_do_not_enter_in_the_stock_window(k):
    k.clock["now"] = dt.datetime(2026, 12, 29, 14, 46)
    _b.paper()
    _b.tick()
    assert _b.held(k) == {}


def test_real_side_refuses_what_the_account_cannot_carry(k):
    k.cash = 104_000.0
    spaper(k)
    _b.tick()
    assert _b.held(k) == {} and _b.log()[0][0] == "skipped_risk_over_1pct"


def test_real_side_is_out_four_sessions_before_expiry(k):
    spaper(k)
    _b.tick()
    r = {"expiry": "2027-01-25", "strategy_tag": VAR["tag"]}
    k.clock["now"] = OUT.replace(minute=9)
    assert R.must_close(main, r) is None
    k.clock["now"] = OUT
    assert "4 sessions" in R.must_close(main, r)
    assert R.must_close(main, dict(r, strategy_tag="fno_multileg__sstrang_monthly10__x")) is None


def test_no_order_call_in_the_paper_file_and_one_hook():
    src = open(os.path.join(ROOT, "fno_stkstrangle_paper.py")).read()
    assert not re.search(r"open_leg|close_leg|place_\w*order|close_market|open_market", src)
    assert open(os.path.join(ROOT, "main.py")).read().count("_stkstr.tick(") == 1
    assert len(set(P.NAMES)) == len(P.NAMES) == 60 and set(P.NAMES) <= set(chain.STOCK_FO_UNDERLYINGS)
