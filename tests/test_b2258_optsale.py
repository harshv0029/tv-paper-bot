"""B-2258: one weekly option sold (NIFTY / SENSEX call, NIFTY put), the paper cells of View 7 and their real side."""
import datetime as dt
import importlib.util
import json
import os
import re
import time
from contextlib import closing

import pytest

import fno_multileg as fml
import fno_optsale_paper as P
import fno_ratio_paper as RP
import fo_directional as D
import fo_optsale_real as R
import kotak_real_fo_orders as KF
import main

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("b2191_fake", os.path.join(ROOT, "tests", "test_b2191_b2193_directional.py"))
_fake = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fake)
base_kotak = _fake.kotak
VAR = {v["kind"]: v for v in P.variants()}
EXP, SX_EXP = dt.date(2027, 1, 5), dt.date(2027, 1, 7)


# ------------------------------------------------------------------------------------------------------------------ paper
@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "r.db"))
    main.init_db()
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda **k: None)
    st = {"spot": 25300.0, "now": dt.datetime(2026, 12, 31, 15, 2), "vol": 65 * 500, "dead": set(), "px": {}}
    rows = [(e, float(k), cp, f"{e:%y%m%d}{k}{cp}", 65) for e in (EXP, dt.date(2027, 1, 12)) for k in range(23500, 27050, 50) for cp in ("CE", "PE")]
    by = {r[3]: r for r in rows}

    def quotes(tokens, seg):
        out = {}
        for t in tokens:
            e, k, cp = by[t][:3]
            out[t] = {} if t in st["dead"] else {"ltp": max(0.05, round(RP.bs(st["spot"], k, RP.years_left(st["now"], e), 0.13, cp), 2)), "last_volume": st["vol"]}
        return {t: dict(v, ltp=st["px"][t]) if t in st["px"] and v else v for t, v in out.items()}
    monkeypatch.setattr(main, "_fno_kotak_contracts", lambda u: (rows, None))
    monkeypatch.setattr(main, "_FNO_KOTAK_CONTRACTS", {u: {"segment": "nse_fo", "rows": rows} for u in ("NIFTY", "SENSEX")})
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


def test_entry_days():
    exps = {EXP, dt.date(2026, 12, 29), dt.date(2027, 1, 12)}
    d = lambda *a: P.entry_day(main, *a)  # noqa: E731
    assert d(3, exps, dt.date(2026, 12, 31)) == EXP and d(2, exps, dt.date(2027, 1, 1)) == EXP and d(3, exps, dt.date(2027, 1, 1)) is None
    assert d("expiry_day", exps, dt.date(2026, 12, 29)) == EXP and d("expiry_day", exps, dt.date(2026, 12, 30)) is None
    assert d("expiry_day", {dt.date(2026, 12, 29), dt.date(2027, 1, 25)}, dt.date(2026, 12, 29)) is None      # an index without weekly options


def test_sells_one_option_worth_a_tenth_of_a_percent_once(env):
    run(env)
    run(env, dt.datetime(2026, 12, 31, 15, 4))
    r = prow("nifty_call3")
    lg = json.loads(r[0]["legs"])
    assert len(r) == len(lg) == 1 and prow("nifty_put2") == prow("sensex_call5") == []
    assert lg[0]["side"] == -1 and lg[0]["option_type"] == "CE" and lg[0]["strike"] > 25300 and lg[0]["entry"] == pytest.approx(25.3, rel=0.35)
    assert r[0]["capital_pts"] == pytest.approx(0.13 * 25300) and json.loads(r[0]["entry_meta"])["stop"] == pytest.approx(3 * lg[0]["entry"])


def test_stop_and_the_step_down(env):
    run(env)
    lg = json.loads(prow("nifty_call3")[0]["legs"])[0]
    look = lambda px, *t: (env["px"].update({lg["token"]: px}), run(env, dt.datetime(*t)), prow("nifty_call3")[0])[2]  # noqa: E731
    r = look(0.4 * lg["entry"], 2027, 1, 1, 11, 0)
    assert json.loads(r["entry_meta"])["stop"] == pytest.approx(3 * lg["entry"])                  # only at the day's end
    r = look(0.4 * lg["entry"], 2027, 1, 1, 15, 20)
    assert json.loads(r["entry_meta"])["stop"] == pytest.approx(1.5 * lg["entry"], abs=0.01) and r["status"] == "open"
    assert look(1.45 * lg["entry"], 2027, 1, 4, 10, 0)["status"] == "open"
    r = look(1.6 * lg["entry"], 2027, 1, 4, 10, 1)
    assert (r["status"], r["close_reason"]) == ("closed", "stop") and r["net_pts"] < 0


def test_expiry_day_exit_and_missing_quote(env):
    run(env)
    lg = json.loads(prow("nifty_call3")[0]["legs"])[0]
    env["dead"].add(lg["token"])
    run(env, dt.datetime(2027, 1, 5, 15, 11))
    assert prow("nifty_call3")[0]["status"] == "open"
    env["dead"].clear()
    run(env, dt.datetime(2027, 1, 5, 15, 12))
    assert prow("nifty_call3")[0]["close_reason"] == "expiry_day_1510"


# ------------------------------------------------------------------------------------------------------------------- real
SYM = "NIFTY27105S"


@pytest.fixture
def k(base_kotak, monkeypatch):
    k = base_kotak
    k.clock["now"] = dt.datetime(2026, 12, 31, 15, 2)
    k.ltp = 25.0
    place = k.place_order

    def at_ltp(**kw):
        k.px = k.ltp
        return place(**kw)
    k.place_order = at_ltp
    k.cash, k.margin = 1_000_000.0, {"ok": True, "reqd_margin_inr": 190_000.0}
    monkeypatch.setattr(main, "_refresh_real_capital_cache", lambda: main._real_capital_cache.update(value=k.cash))
    monkeypatch.setattr(main, "_real_loss_budget", lambda c: {"ok": True, "real_pnl_today": 0.0, "left_inr": 9_000.0})
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "is_trading_enabled", lambda c: True)
    monkeypatch.setattr(main, "_fno_ml_table_ready", lambda: True)
    monkeypatch.setattr(KF, "check_margin_affordable", lambda **kw: k.margin)
    monkeypatch.setattr(main, "_fno_v6_real_contract", lambda u, ot, exp, s: ({
        "underlying": u, "right": ot, "expiry": EXP.isoformat(), "strike": s, "premium": k.ltp, "kotak_trading_symbol": SYM, "instrument_token": "S",
        "exchange_segment": "nse_fo", "lot_size": 65}, None))
    monkeypatch.setattr(main, "_option_ltp", lambda r: k.ltp)
    with closing(main.get_db()) as c:
        c.execute("DELETE FROM strategy_viable_stack")
        c.execute("INSERT INTO strategy_viable_stack (names, label, created_at) VALUES ('[]', 'pfnet(1.23-99), min(30), maxhold(144)', 1)")
        c.commit()
    return k


def paper(kind="nifty_call3", ts=None):
    lg = {"contract": "NIFTY 25800 CE 05-Jan-2027", "side": -1, "option_type": "CE", "strike": 25800.0, "expiry": "05-Jan-2027", "entry": 25.0, "last": 25.0,
          "token": "S", "seg": "nse_fo", "spot": 25300.0}
    with closing(main.get_db()) as c:
        main._fno_ml_open(c, fml.BY_TAG[VAR[kind]["tag"]], "NIFTY", [lg], "t", ts or time.time(), "2026-12-31", {"stop": 75.0, "credit": 25.0})
        c.commit()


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


def trig(k):
    return [float(s["trgPrc"]) for s in k.stops()]


def test_sells_one_lot_with_the_stop_at_three_times(k):
    paper()
    tick()
    assert k.net(SYM) == -65 and trig(k) == [75.0]
    with closing(main.get_db()) as c:
        assert D.reserved_inr(c) == pytest.approx(65 * (50 + 3.75))
    n = len(k.book)
    tick()
    assert len(k.book) == n


@pytest.mark.parametrize("change,status", [
    ({"cash": 110_000.0}, "skipped_risk_over_1pct"), ({"cash": None}, "skipped_kotak_balance_unread"), ({"margin": {"ok": False}}, "skipped_kotak_margin_unread"),
    ({"margin": {"ok": True, "reqd_margin_inr": 499_000.0}}, "skipped_not_enough_money"), ({"ltp": 0.0}, "skipped_no_live_price")])
def test_any_limit_that_fails_sends_nothing_and_says_why(k, change, status):
    for a, v in change.items():
        setattr(k, a, v)
    paper()
    tick()
    tick()
    assert k.book == [] and [s for s, _ in log()] == [status]


def test_switch_loss_room_viability_age(k, monkeypatch):
    paper(ts=time.time() - 3600)
    tick()
    assert log() == []
    sql("DELETE FROM fno_ml_paper_trades")
    paper()
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: False)
    tick()
    assert log() == [] and k.book == []
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "_real_loss_budget", lambda c: {"ok": True, "real_pnl_today": None})
    tick()
    assert log()[-1][0] == "skipped_daily_loss_room"
    sql("DELETE FROM fno_ml_paper_trades")
    sql("UPDATE strategy_viable_stack SET label = 'pfnet(1.5-99), min(30), maxhold(144)'")
    paper()
    tick()
    assert log()[-1][0] == "skipped_strategy_not_viable" and k.book == []


def test_the_stop_at_kotak_comes_down_with_the_paper_one_and_never_up(k):
    paper()
    tick()
    k.ltp = 10.0
    sql("UPDATE fno_ml_paper_trades SET entry_meta = ?", json.dumps({"stop": 37.5}))
    tick()
    assert trig(k) == [37.5] and k.net(SYM) == -65
    sql("UPDATE fno_ml_paper_trades SET entry_meta = ?", json.dumps({"stop": 75.0}))
    tick()
    assert trig(k) == [37.5]


def test_refused_stop_leaves_nothing_open(k):
    k.refuse = {("SL", "B")}
    paper()
    tick()
    assert k.net(SYM) == 0 and k.stops() == []


def test_overnight_expiry_day_and_paper_exit(k):
    paper()
    tick()
    k.next_day()
    k.clock["now"] = dt.datetime(2027, 1, 1, 9, 15)
    tick()
    assert k.net(SYM) == -65 and trig(k) == [75.0]
    k.next_day()
    k.clock["now"] = dt.datetime(2027, 1, 5, 15, 10)
    tick()
    assert k.net(SYM) == 0 and k.stops() == []


def test_follows_the_paper_exit(k):
    paper()
    tick()
    sql("UPDATE fno_ml_paper_trades SET status = 'closed', close_reason = 'stop'")
    tick()
    assert k.net(SYM) == 0 and k.stops() == []


def test_only_the_real_file_sends_orders():
    src = open(os.path.join(ROOT, "fno_optsale_paper.py")).read()
    assert not re.search(r"open_leg|close_leg|place_\w*order|close_market|open_market", src)
    assert open(os.path.join(ROOT, "main.py")).read().count("fo_optsale_real.tick(") == 1
