"""B-2367 to B-2369: the real side of the books' rules, a dry run of every rule on the made-up Kotak of the B-2191 tests: entry, size, stop, exit, refusals."""
import datetime as dt
import importlib.util
import json
import os
import re
import time
from contextlib import closing

import pandas as pd
import pytest

import book_shares as K
import fno_book_paper as B
import fno_multileg as fml
import fno_ratio_paper as P
import fo_book_real as R
import fo_bookfut_real as F
import fo_directional as D
import kotak_real_fo_orders as KF
import main
import nse_fo_chain
import oi_washout as W

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("b2191_fake3", os.path.join(ROOT, "tests", "test_b2191_b2193_directional.py"))
_fake = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fake)
base_kotak = _fake.kotak
VAR = {v["kind"]: v for v in B.variants()}
NOW, EXP, FEXP = dt.datetime(2026, 12, 31, 15, 2), dt.date(2027, 1, 28), "2027-01-28"
SPOT, IV, FUT = 25300.0, 0.14, "NIFTY27JANFUT"


@pytest.fixture
def k(base_kotak, monkeypatch):  # noqa: F811
    k = base_kotak
    k.clock["now"], k.spot, k.iv, k.asked, k.sent = NOW, SPOT, IV, [], []
    k.cash, k.margin = 50_000_000.0, {"ok": True, "reqd_margin_inr": 200_000.0}

    def price(sym):
        if sym.endswith("FUT"):
            return round(k.spot * 1.004, 2)
        strike, cp = float(sym[-7:-2]), sym[-2:]
        return max(0.1, round(P.bs(k.spot, strike, P.years_left(k.clock["now"], EXP), k.iv, cp), 2))
    k.price, place = price, k.place_order

    def by_symbol(**kw):
        k.px = price(kw["trading_symbol"])
        k.sent.append((kw["trading_symbol"], kw.get("transaction_type"), kw.get("order_type")))
        return place(**kw)
    k.place_order = by_symbol
    monkeypatch.setattr(main, "_refresh_real_capital_cache", lambda: main._real_capital_cache.update(value=k.cash))
    monkeypatch.setattr(main, "_real_loss_budget", lambda c: {"ok": True, "real_pnl_today": 0.0, "left_inr": 900_000.0})
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "is_trading_enabled", lambda c: True)
    monkeypatch.setattr(main, "_fno_ml_table_ready", lambda: True)
    monkeypatch.setattr(main, "_fno_kotak_spot", lambda u: (k.spot, 0.0))
    monkeypatch.setattr(KF, "check_margin_affordable", lambda **kw: k.asked.append((kw["instrument_token"], kw["transaction_type"], kw["quantity"])) or k.margin)
    monkeypatch.setattr(main, "_fno_v6_real_contract", lambda u, ot, exp, s: ({
        "underlying": u, "right": ot, "expiry": EXP.isoformat(), "strike": s, "premium": price(f"NIFTY27JAN{s:.0f}{ot}"), "kotak_trading_symbol": f"NIFTY27JAN{s:.0f}{ot}",
        "instrument_token": f"{s:.0f}{ot}", "exchange_segment": "nse_fo", "lot_size": 65}, None))
    k.fut = {"underlying": "NIFTY", "kotak_trading_symbol": FUT, "instrument_token": "FUT", "exchange_segment": "nse_fo", "lot_size": 65, "expiry": FEXP, "dte": 28, "tick_size": 0.1}
    monkeypatch.setattr(nse_fo_chain, "select_nse_future", lambda u, not_before=None: (k.fut, None) if str(not_before) <= k.fut["expiry"] else (None, "no_future_that_lasts"))
    monkeypatch.setattr(main, "_option_ltp", lambda r: price(r["kotak_trading_symbol"]))
    monkeypatch.setattr(R, "_OVER", {})
    with closing(main.get_db()) as c:
        c.execute("DELETE FROM strategy_viable_stack")
        c.execute("INSERT INTO strategy_viable_stack (names, label, created_at) VALUES ('[]', 'pfnet(1.0-99), min(30), maxhold(144)', 1)")
        c.commit()
    return k


def paper(k, kind, ts=None):
    """The paper row as fno_book_paper opens it: strikes in straddles around the index."""
    v, t, legs = VAR[kind], P.years_left(NOW, EXP), []
    s = sum(P.bs(SPOT, SPOT, t, IV, cp) for cp in ("CE", "PE"))
    for right, dist, lots in B.SHAPES[v["shape"]]:
        if right == "FUT":
            legs.append(B.fut_leg("NIFTY", lots, SPOT))
            continue
        x = round((SPOT + (1 if right == "CE" else -1) * dist * s) / 50) * 50
        px = k.price(f"NIFTY27JAN{x}{right}")
        legs.append({"contract": f"NIFTY {x} {right}", "side": lots, "option_type": right, "strike": float(x), "expiry": "28-Jan-2027", "entry": px, "last": px,
                     "token": f"{x}{right}", "seg": "nse_fo", "spot": SPOT})
    meta = {"spot": SPOT, "straddle": s, "base": B.base_of(legs, s), "sessions": 20, "expiry": EXP.isoformat()}
    with closing(main.get_db()) as c:
        main._fno_ml_open(c, v, "NIFTY", legs, "t", ts or time.time(), "2026-12-31", meta)
        c.commit()
    return legs, meta


def sql(q, *a):
    with closing(main.get_db()) as c:
        c.execute(q, a)
        c.commit()


def tick(mod=R):
    with closing(main.get_db()) as c:
        D.sync_all(main, c)
        mod.tick(main, c)


def log():
    with closing(main.get_db()) as c:
        return [(r["status"], r["detail"] or "") for r in c.execute("SELECT * FROM real_fo_trades ORDER BY id")]


def legs_open(k):
    with closing(main.get_db()) as c:
        return {r["kotak_trading_symbol"]: (1 if r["side"] == "B" else -1) * r["qty"] for r in D.rows(c) if k.net(r["kotak_trading_symbol"])}


def sym(lg):
    return FUT if lg["option_type"] == "FUT" else f"NIFTY27JAN{lg['strike']:.0f}{lg['option_type']}"


def rank(s, q):
    return 2 if s.endswith("FUT") else 3 if q > 0 else 1


def test_the_numbers_are_those_of_the_replay():
    j = json.load(open(os.path.join(ROOT, "docs/backtest_data/b2367_books_real_20270102.json")))["options_real_stop_1x"]
    assert set(R.STATS) == set(VAR) == set(j) and all(R.STATS[x] == (j[x]["pfnet"], j[x]["n"], j[x]["hold_hrs"]) and j[x]["pfnet"] > 1 for x in j)


@pytest.mark.parametrize("kind", list(VAR))
def test_every_option_rule_opens_whole_with_a_stop_on_each_leg(k, kind):
    legs, _ = paper(k, kind)
    tick()
    want = {sym(lg): 65 * lg["side"] for lg in legs}
    assert legs_open(k) == want, log()
    st = {s["trdSym"]: s for s in k.stops()}
    assert set(st) == set(want)
    for s, q in want.items():
        trig = float(st[s]["trgPrc"])
        assert int(st[s]["qty"]) == abs(q) and (trig < k.price(s) if q > 0 else trig > k.price(s))
    first = [s for s, _t, ot in k.sent if ot == "MKT"]
    assert [rank(s, want[s]) for s in first] == sorted((rank(s, want[s]) for s in first), reverse=True)     # what is sold goes out last
    n = len(k.book)
    tick()
    assert len(k.book) == n and "book_open" in {s for s, _ in log()}


@pytest.mark.parametrize("kind", list(VAR))
def test_every_option_rule_is_stopped_at_its_budget(k, kind, monkeypatch):
    legs, meta = paper(k, kind)
    tick()
    limit, v = R.budget_of(VAR[kind], meta), VAR[kind]
    px, t = [k.price(sym(lg)) for lg in legs], P.years_left(NOW, EXP)
    lv = R.levels(legs, px, SPOT, t, limit)
    if not (lv["lo"] or lv["hi"]):
        assert lv["worst"] <= limit + 1e-6 and v["shape"] in ("revironfly", "collar", "futput", "jade")               # its loss is limited by its own legs
        return
    k.spot = lv["lo"] * 0.998 if lv["lo"] else lv["hi"] * 1.002
    n, clock = len(k.sent), [time.time()]
    monkeypatch.setattr(R.time, "time", lambda: clock[0])
    for _ in range(5):
        tick()
        clock[0] += 30
    assert legs_open(k) == {} and k.stops() == [], log()
    out = [s for s, _x, ot in k.sent[n:] if ot == "MKT"]
    want = {sym(lg): lg["side"] for lg in legs}
    sold = [i for i, s in enumerate(out) if rank(s, want[s]) == 1]
    assert not sold or not [i for i, s in enumerate(out) if rank(s, want[s]) == 3] or max(sold) < min(i for i, s in enumerate(out) if rank(s, want[s]) == 3)


def test_one_bad_price_does_not_close_a_set(k, monkeypatch):
    paper(k, "put05_15pop")
    tick()
    clock = [time.time()]
    monkeypatch.setattr(R.time, "time", lambda: clock[0])
    monkeypatch.setattr(D, "sync_all", lambda *a, **kw: [])
    k.spot = 24000.0
    tick()
    clock[0] += 30
    k.spot = SPOT
    tick()
    clock[0] += 30
    k.spot = 24000.0
    tick()
    assert len(legs_open(k)) == 1
    clock[0] += 30
    tick()
    assert legs_open(k) == {} and "its stop is" in " ".join(d for _s, d in log())


@pytest.mark.parametrize("change,status", [
    ({"cash": 60_000.0}, "skipped_risk_over_1pct"), ({"cash": None}, "skipped_kotak_balance_unread"),
    ({"margin": {"ok": True, "reqd_margin_inr": 26_000_000.0}}, "skipped_not_enough_money"), ({"margin": {"ok": False}}, "skipped_kotak_margin_unread"),
    ({"margin": {"ok": False, "reqd_margin_inr": 200_000.0}}, "skipped_not_enough_money")])
@pytest.mark.parametrize("kind", ["put15pop", "covcallitm15", "hedstrangle4"])
def test_any_limit_that_fails_sends_nothing_and_says_why(k, kind, change, status):
    for a, v in change.items():
        setattr(k, a, v)
    paper(k, kind)
    tick()
    tick()
    assert k.book == [] and [s for s, _ in log()] == [status]


def test_a_future_must_outlive_the_set(k):
    k.fut["expiry"] = "2026-12-31"
    paper(k, "collar30")
    tick()
    paper(k, "hedstrangle4")
    tick()
    assert k.book == [] and [s for s, _ in log()] == ["skipped_contract"] * 2


def test_refused_leg_filled_stop_and_paper_exit_close_all(k):
    place = k.place_order

    def refuse(**kw):
        k.refuse = {("MKT", "S")} if kw["trading_symbol"].endswith("CE") else set()
        return place(**kw)
    k.place_order = refuse
    paper(k, "collar30")
    tick()
    assert legs_open(k) == {} and k.stops() == [] and "failed" in {s for s, _ in log()}
    k.place_order, k.refuse = place, set()
    for change in ("stop", "paper"):
        sql("DELETE FROM fno_ml_paper_trades")
        legs, _ = paper(k, "jade30", ts=time.time() + (1 if change == "stop" else 2))
        tick()
        assert len(legs_open(k)) == 3, log()
        if change == "stop":
            s = next(x for x in k.stops() if x["trdSym"] == sym(legs[0]))
            s.update(fldQty=s["qty"], avgPrc="500", ordSt="complete")
        else:
            sql("UPDATE fno_ml_paper_trades SET status = 'closed', close_reason = 'profit_50pct'")
        tick()
        tick()
        assert legs_open(k) == {} and k.stops() == []


def test_the_defence_is_taken_dropped_and_its_stop_ends_the_set(k):
    legs, meta = paper(k, "hedstraddle30")
    tick()
    assert ("FUT", "B", 65) in k.asked and len(legs_open(k)) == 2
    before = {s["trdSym"]: float(s["trgPrc"]) for s in k.stops()}
    k.spot = SPOT + 300
    with_fut = legs + [B.fut_leg("NIFTY", 1, k.spot)]
    sql("UPDATE fno_ml_paper_trades SET legs = ?", json.dumps(with_fut))
    tick()
    tick()
    assert legs_open(k)[FUT] == 65 and len(k.stops()) == 3
    after = {s["trdSym"]: float(s["trgPrc"]) for s in k.stops()}
    assert after[sym(legs[1])] < before[sym(legs[1])] and after[sym(legs[0])] == before[sym(legs[0])]        # tighter where less is left, never looser
    k.spot = SPOT - 20
    with_fut[2].update(out=True, last=-320.0)
    sql("UPDATE fno_ml_paper_trades SET legs = ?", json.dumps(with_fut))
    tick()
    tick()
    assert len(legs_open(k)) == 2 and FUT not in legs_open(k)
    k.spot = SPOT - 300
    sql("UPDATE fno_ml_paper_trades SET legs = ?", json.dumps(with_fut + [B.fut_leg("NIFTY", -1, k.spot)]))
    tick()
    assert legs_open(k)[FUT] == -65
    s = next(x for x in k.stops() if x["trdSym"] == FUT)
    s.update(fldQty=s["qty"], avgPrc="25500", ordSt="complete")
    tick()
    tick()
    assert legs_open(k) == {} and k.stops() == []


def test_kept_overnight_and_out_on_expiry_day(k):
    paper(k, "covcall30")
    tick()
    k.next_day()
    k.clock["now"] = dt.datetime(2027, 1, 1, 9, 15)
    tick()
    assert len(legs_open(k)) == 2 and len(k.stops()) == 2
    k.next_day()
    k.clock["now"] = dt.datetime(2027, 1, 28, 15, 10)
    tick()
    tick()
    assert legs_open(k) == {}


def test_switch_age_and_viability(k, monkeypatch):
    paper(k, "put15pop", ts=time.time() - 3600)
    tick()
    assert log() == []
    sql("DELETE FROM fno_ml_paper_trades")
    paper(k, "put1x2_15")
    sql("UPDATE strategy_viable_stack SET label = 'pfnet(1.23-99), min(30), maxhold(144)'")
    tick()
    assert [s for s, _ in log()] == ["skipped_strategy_not_viable"] and k.book == []
    sql("DELETE FROM fno_ml_paper_trades")
    paper(k, "put15pop")
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: False)
    tick()
    assert k.book == []


# ------------------------------------------------------------------------------------------------------------------ View 8
@pytest.fixture
def fut(k, monkeypatch):
    k.px0 = 400.0
    monkeypatch.setattr(main, "_option_ltp", lambda r: k.px0)
    k.price = None
    place = _fake.Kotak.place_order

    def at_px(**kw):
        k.px = k.px0
        return place(k, **kw)
    k.place_order = at_px
    k.clock["now"] = dt.datetime(2027, 1, 4, 9, 20)
    k.month = []
    sf = {"underlying": "BEL", "kotak_trading_symbol": "BEL27FEBFUT", "instrument_token": "F1", "exchange_segment": "nse_fo", "lot_size": 100, "expiry": "2027-02-25", "dte": 52, "tick_size": 0.05}
    monkeypatch.setattr(nse_fo_chain, "select_nse_future", lambda u, not_before=None: k.month.append(not_before) or (sf, None))
    monkeypatch.setattr(main, "_switch_allows_entries", lambda c: True)
    monkeypatch.setattr(main, "_viability_verdict", lambda t, check_switch=True: (True, "viable"))
    monkeypatch.setattr(main, "_fno_fut_table_ready", lambda: True)
    return k


def fut_paper(tag, risk=10.0, ts=None):
    sd = W.RULES[tag].get("side", 1)
    r = {"view": 8, "tag": tag, "day": "2027-01-04", "status": "open", "src_engine": W.ENGINE, "src_strategy": "x", "symbol": "BEL", "direction": "long" if sd > 0 else "short",
         "src_entry_ts": 1.8e9, "src_entry_price": 400.0, "opened_ts": ts or time.time(), "lot_size": 100, "fut_symbol": "BEL27JANFUT", "fut_token": "F1", "fut_expiry": "2027-01-28",
         "fut_entry": 400.0, "fut_last": 400.0, "last_ts": time.time(), "state": json.dumps({"risk": risk}), "open_reason": "why"}
    sql(f"INSERT INTO {main._FNO_FUT_TABLE} ({','.join(r)}) VALUES ({','.join('?' * len(r))})", *r.values())


@pytest.mark.parametrize("tag", W.BOOK_TAGS)
def test_every_candle_rule_opens_one_lot_with_its_stop_and_follows_the_paper_exit(fut, tag):
    k, sd = fut, W.RULES[tag].get("side", 1)
    fut_paper(tag)
    tick(F)
    assert legs_open(k) == {"BEL27FEBFUT": 100 * sd}, log()
    s = k.stops()
    assert len(s) == 1 and float(s[0]["trgPrc"]) == pytest.approx(400 - sd * 10, abs=.11) and int(s[0]["qty"]) == 100
    assert k.month == ["2027-02-06" if W.RULES[tag]["hold"] >= 20 and W.RULES[tag]["atr_k"] >= 1 else "2027-01-09"]
    n = len(k.book)
    tick(F)
    assert len(k.book) == n
    sql(f"UPDATE {main._FNO_FUT_TABLE} SET status = 'closed', close_reason = 'target_3r'")
    tick(F)
    assert legs_open(k) == {} and k.stops() == [] and main._registry_entry(tag).metrics.pfnet > 1 and "real money" in main._registry_entry(tag).notes


def test_candle_rules_refuse_and_say_why(fut, monkeypatch):
    k, tag = fut, W.TAG_TWOBAR
    fut_paper(tag, risk=40.0)
    k.cash = 60_000.0
    tick(F)
    tick(F)
    assert k.book == [] and [s for s, _ in log()] == ["skipped_future_limits"] and "1% of half the free cash" in log()[0][1]
    sql(f"DELETE FROM {main._FNO_FUT_TABLE}")
    sql("DELETE FROM real_fo_trades")
    k.cash = 50_000_000.0
    fut_paper(tag, risk=0)
    tick(F)
    assert k.book == [] and log()[-1][0] == "skipped_no_stop"
    sql(f"DELETE FROM {main._FNO_FUT_TABLE}")
    fut_paper(tag, ts=time.time() - 3600)
    tick(F)
    assert k.book == []


def test_candle_future_ends_before_delivery_and_after_its_sessions(fut):
    r = {"expiry": "2027-02-25", "underlying": "BEL", "strategy_tag": W.TAG_SPIKE, "day": "2027-01-04", "src": "bookfut", "state": "open"}
    fut.clock["now"] = dt.datetime(2027, 1, 12, 10, 0)
    assert D._must_close(main, r) is None
    fut.clock["now"] = dt.datetime(2027, 1, 25, 10, 0)
    assert "its rule ends after 10" in D._must_close(main, r)
    assert "rule no longer exists" in D._must_close(main, dict(r, strategy_tag="gone"))


def test_future_pick_takes_the_month_that_lasts(monkeypatch):
    day = nse_fo_chain._ist_date()
    rows = [{"pInstType": "FUTSTK", "pExpiryDate": n, "pTrdSymbol": f"X{n}", "pSymbol": n, "lLotSize": 10} for n in (10, 40, 70)]
    monkeypatch.setattr(nse_fo_chain, "_fo_rows", lambda u, option_type=None: (rows, None))
    monkeypatch.setattr(nse_fo_chain, "_parse_expiry", lambda n: day + dt.timedelta(days=n))
    monkeypatch.setattr(nse_fo_chain, "_row_tick", lambda r: 0.05)
    f = lambda n: nse_fo_chain.select_nse_future("RELIANCE", *(() if n is None else ((day + dt.timedelta(days=n)).isoformat(),)))  # noqa: E731
    assert f(None)[0]["dte"] == 10 and f(10)[0]["dte"] == 10 and f(33)[0]["dte"] == 40 and f(90)[0] is None and "no_future_that_lasts" in f(90)[1]


# ------------------------------------------------------------------------------------------------------------------ shares
def daily(last, n=90, slope=0.0, end="2027-01-01"):
    d = pd.bdate_range(end=end, periods=n)
    base = [(100 - slope * i, 101 - slope * i, 99 - slope * i, 100 - slope * i) for i in range(n - len(last))] + list(last)
    return pd.DataFrame(base, columns=["Open", "High", "Low", "Close"]).assign(Date=d.strftime("%Y-%m-%d"), Volume=1e6)


def test_share_lists_and_live_entry(monkeypatch):
    f = {"AAA.NS": daily([(100, 100.3, 96, 100.1)]), "BBB.NS": daily([(100, 100.2, 97, 97.2), (97.3, 100.3, 97.2, 100.1)]), "CCC.NS": daily([]), "DDD.NS": daily([(100, 100.3, 96, 100.1)], end="2026-12-31")}
    monkeypatch.setattr(K, "STATE", {"key": None, "lists": {}})
    li = K.todays(f, "2027-01-01", "2027-01-04")
    by = {K.SWING[t]: [r[0] for r in v] for t, v in li.items()}
    assert {k: v for k, v in by.items() if v or k in ("rejection_long", "newlow_long", "twobar_long")} == {"rejection_long": ["AAA.NS"], "newlow_long": [], "twobar_long": ["BBB.NS"]}                # DDD's candle of yesterday is missing
    a = next(r[1] for r in li["book24_share__rejectionday__long__1d__atr4d0_h20__v1"])
    assert a == pytest.approx((13 * 2 + 4.3) / 14) and K.stop_price(100, a) == pytest.approx(100 - 4 * a)
    seen = []
    monkeypatch.setattr(main, "_breadth_symbols", lambda: list(f))
    monkeypatch.setattr(main, "_nse_equity_market_open_now", lambda: True)
    monkeypatch.setattr(main, "_prev_regular_session", lambda t: "2027-01-01")
    monkeypatch.setattr(main, "_list_swing_enter", lambda c, tag, rows, stop, why, day, cap, today: seen.append((K.SWING[tag], [r[0] for r in rows], stop(100, 2.0), day)) or len(rows))
    assert main._run_book_swing_entries(None, f, 1.0, "2027-01-04") == 2
    assert seen[:3] == [("rejection_long", ["AAA.NS"], 92.0, "2027-01-01"), ("newlow_long", [], 92.0, "2027-01-01"), ("twobar_long", ["BBB.NS"], 92.0, "2027-01-01")]


def test_share_rules_are_wired_through_the_swing_engine():
    src = open(os.path.join(ROOT, "main.py")).read()
    assert src.count("_run_book_swing_entries(conn, dfs, capital, today)") == 1 and 'pos["strategy"] in _bks.SWING' in src
    for t in K.SWING:
        d = main._registry_entry(t)
        assert d.metrics.pfnet > 1 and main._STRATEGY_TAG_TO_REGISTRY_NAME[t] == t and "4xATR14" in main._swing_sl_text(t) if hasattr(main, "_swing_sl_text") else d.metrics.pfnet > 1


def test_every_shape_is_the_one_that_was_tested():
    """B-2370: the iron butterfly was built the other way round than its backtest."""
    pat, near = {}, lambda z: sorted((r, float(d), n) for r, d, n in z)
    t = open(os.path.join(ROOT, "docs/research/books_13_16/ob.py")).read()
    t += open(os.path.join(ROOT, "docs/research/books_17_25/mk.py")).read()
    for n, body in re.findall(r'"([\w.]+)":\[((?:[CP]_\(|\(0,"F").*?)\](?=[,}\n])', t):
        pat[n] = [("FUT", 0, int(a)) for a in re.findall(r'\(0,"F",0,(-?\d)\)', body)] + [
            ({"C": "CE", "P": "PE"}[a], float(b), int(c)) for a, b, c in re.findall(r"([CP])_\((-?[\d.]+),(-?\d)\)", body)]
    w = open(os.path.join(ROOT, "docs/research/books_17_25/wired.py")).read()
    names = dict(re.findall(r'"(\w+)": "([\w.]+)"', w))
    flipped = set(re.findall(r'"(\w+)"', re.search(r"CR = \{(.*?)\}", w).group(1)))
    for shape, legs in B.SHAPES.items():
        sd = -1 if shape in flipped else 1
        assert near(legs) == near((r, d, sd * n) for r, d, n in pat[names[shape]]), shape


@pytest.mark.parametrize("kind", list(VAR))
def test_planned_loss_counts_time_as_well_as_a_move(k, kind):
    """A set that stands still to expiry, or moves anywhere by then, never loses more than was planned for, up to its stop."""
    legs, meta = paper(k, kind)
    px, limit = [k.price(sym(lg)) for lg in legs], R.budget_of(VAR[kind], meta)
    lv = R.levels(legs, px, SPOT, P.years_left(NOW, EXP), limit)
    for x in range(20000, 31000, 250):
        end = sum(lg["side"] * (p - (p * x / SPOT if lg["option_type"] == "FUT" else max((x - lg["strike"]) * (1 if lg["option_type"] == "CE" else -1), 0))) for lg, p in zip(legs, px))
        assert min(end, limit) <= lv["worst"] + 20
    assert kind != "revironfly15" or lv["worst"] == pytest.approx(limit)


def test_only_the_real_files_send_orders():
    assert not re.search(r"open_leg|close_leg|place_\w*order|close_market|open_market", open(os.path.join(ROOT, "fno_book_paper.py")).read())
    src = open(os.path.join(ROOT, "main.py")).read()
    assert src.count("fo_book_real.tick(") == 1 and src.count("fo_bookfut_real.tick(") == 1 and src.count("steps.append(_fo_book_tick)") == 1
    assert main.FO_FUTURE_REAL is False and main.FO_SELL_OPTION_REAL is False and len(fml.BY_TAG) == len(fml.VARIANTS)
