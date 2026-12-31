"""B-2314 / B-2315 / B-2316 / B-2317 (B-2022 daily discovery, 31-Dec-2026): sector rules after world and VIX moves, the first session after a holiday."""
import datetime as dt
import json

import pandas as pd
import pytest

import fno_iv_families as F
import fno_iv_paper as ivp
import main
import market_day as M
import oi_washout as W
import strategy_registry as sr
from tests.test_b2079_iv_paper import chain, ml_rows
from tests.test_b2079_iv_paper import env as iv_env  # noqa: F401
from tests.test_b2123_oi_washout import SIG, env, reasons, step  # noqa: F401
from tests.test_b2267_market_day import eng, step as mstep  # noqa: F401

DAYS = pd.bdate_range("2026-11-02", periods=30)
ROWS = {s: {"sym": s, "close": 100.0, "atr": 2.0} for s in ("TCS", "INFY", "SBIN", "CIPLA", "MARUTI", "SAIL", "IOC", "RELIANCE")}


def ser(last, base=1.0):
    """Closes whose last moves are `last` (in %); flat falling before."""
    m, p, out = [-.1] * (len(DAYS) - len(last)) + list(last), 100.0 * base, []
    for x in m:
        p *= 1 + x / 100
        out.append(p)
    return pd.Series(out, DAYS)


def lists(nifty, vix):
    return {k: [r["sym"] for r in v] for k, v in W.sector_lists(ROWS, nifty, vix, DAYS[-1]).items()}


def test_sector_lists_fire_once_and_the_world_rules_are_always_listed():
    r = lists(ser([.2, .2, .2]), ser([-9]))
    assert r["vix8_it"] == ["INFY", "TCS"] and r["vix8_pharma"] == ["CIPLA"] and r["up3_fuel"] == ["IOC"] and r["up4_bank"] == []
    assert r["us15_auto"] == ["MARUTI"] and r["us15_bank"] == ["SBIN"] and r["copper4_metal"] == ["SAIL"]
    r = lists(ser([.2, .2, .2, .2]), ser([-9, 1, 1]))
    assert r["vix8_it"] == [] and r["up3_fuel"] == [] and r["up4_bank"] == ["SBIN"]          # both were already true days ago
    assert lists(ser([.2, .2]), ser([-7.9]))["vix8_it"] == []
    late = W.sector_lists(ROWS, ser([.2, .2, .2])[:-1], ser([-9])[:-1], DAYS[-1])             # no close of that day: no list
    assert late["vix8_it"] == [] and late["up3_fuel"] == []


def frame(moves, end="2026-12-08"):
    s = ser(moves)
    return pd.DataFrame({"Date": [str(d.date()) for d in pd.bdate_range(end=end, periods=len(s))], "Close": s.to_numpy()})


def test_world_move_reads_the_last_finished_session():
    rule = W.RULES["event_fut__us15dn_auto__long__1d__atr4d0_exitfixed_h10__v1"]

    def m(f):
        return type("m", (), {"fetch_ohlc": staticmethod(lambda s, p, i: f)})
    assert W.world_move(m(frame([-1.6])), rule, "2026-12-08") and not W.world_move(m(frame([-1.4])), rule, "2026-12-08")
    assert not W.world_move(m(frame([-1.6, 0, 0, -1.6])), rule, "2026-12-08")                 # second fall within 5 sessions
    assert W.world_move(m(frame([-1.6, 3], end="2026-12-09")), rule, "2026-12-08")            # today's forming candle is left out
    with pytest.raises(ValueError):
        W.world_move(m(frame([-1.6], end="2026-12-03")), rule, "2026-12-08")
    copper = W.RULES["event_fut__copper4dn5_metal__short__1d__atr4d0_exitfixed_h1__v1"]
    assert W.world_move(m(frame([-.9, -.9, -.9, -.9, -1])), copper, "2026-12-08")


@pytest.mark.parametrize("ok,want", [(True, "short"), (False, None)])
def test_copper_rule_sells_for_one_day_on_paper(env, monkeypatch, ok, want):  # noqa: F811
    tag = "event_fut__copper4dn5_metal__short__1d__atr4d0_exitfixed_h1__v1"
    monkeypatch.setattr(W, "world_move", lambda m, r, d: ok)
    env["list"] = {"signal_date": "2026-12-08", "signals": [], "copper4_metal": [dict(SIG, why="copper fell")]}
    r = step(9)
    assert (r and r["direction"]) == want
    if ok:
        assert r["tag"] == tag and step(9, 15, 21)["close_reason"] == "time_1d"


def test_no_world_price_is_said_once(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(W, "world_move", lambda *a: 1 / 0)
    env["list"] = {"signal_date": "2026-12-08", "signals": [], "us15_bank": [dict(SIG, why="x")]}
    assert step(9) is None and step(9, 10, 32) is None and step(9, 10, 33) is None
    assert reasons().count("skipped_world_price_missing") == 1


def test_first_session_after_a_holiday():
    cal = {"2027-01-25", "2027-01-27", "2027-01-28", "2027-01-29", "2027-02-01"}
    m = type("m", (), {"_nse_regular_trading_day": staticmethod(lambda d: f"{d:%Y-%m-%d}" in cal),
                       "_prev_regular_session": staticmethod(lambda t: max(x for x in cal if x < t))})
    for day, yes in (("2027-01-27", True), ("2027-01-28", False), ("2027-02-01", False)):
        assert M.after_holiday(m, day) is yes and ivp.after_holiday(m, dt.date.fromisoformat(day)) is yes


def test_index_short_after_a_holiday_is_paper_only(eng, monkeypatch):  # noqa: F811
    monkeypatch.setattr(M, "real_open", lambda *a, **k: 1 / 0)
    assert mstep(eng, 565)[0] == 0
    monkeypatch.setattr(M, "after_holiday", lambda m, t: True)
    n, rows = mstep(eng, 566)
    assert {r["tag"] for r in rows} <= {M.T_HOLN, M.T_HOLB} and n == len(rows) >= 1 and all(r["direction"] == "short" for r in rows)
    assert mstep(eng, 567)[0] == 0
    assert all(M.INDEX[t]["paper"] and not M.INDEX[t].get("put") for t in (M.T_HOLN, M.T_HOLB))


def test_put_and_put_spread_open_after_the_first_bar(iv_env, monkeypatch):  # noqa: F811
    now = dt.datetime(2026, 12, 23, 9, 33)
    bars = [(dt.datetime(2026, 12, 22, 9, 15) + dt.timedelta(minutes=15 * i), 26050., 26060., 26040., 26050.) for i in range(25)]
    bars += [(dt.datetime(2026, 12, 23, 9, 15), 26050., 26060., 26040., 26050.)]
    monkeypatch.setattr(ivp, "bars", lambda m, u, tf, n: bars if tf == "15m" else [])
    monkeypatch.setattr(ivp, "live_px", lambda m, u, ts: 26050.0)
    monkeypatch.setattr(main, "_fno_ml_chains", lambda ts: chain())
    v6 = next(v for v in main.FNO_MOMO_ALL_VARIANTS if v["tag"] == F.V6_EVENT[0]["tag"])
    assert main._fno_v6_parked(v6["tag"])
    with main.closing(main.get_db()) as c:
        ivp.view7_enter(main, c, {}, now, now.timestamp())
        assert not ml_rows(c) and not ivp.view6_step(main, c, v6, {}, now, now.timestamp())   # 22-Dec was a session
        monkeypatch.setattr(ivp, "after_holiday", lambda m, d: True)
        ivp.view7_enter(main, c, {}, now, now.timestamp())
        r = ml_rows(c)
        assert [x["tag"] for x in r] == [F.V7_EVENT[0]["tag"]]
        assert [(x["strike"], x["option_type"], x["side"]) for x in json.loads(r[0]["legs"])] == [(26050.0, "PE", 1), (25800.0, "PE", -1)]
        a = ivp.view6_step(main, c, v6, {}, now, now.timestamp())
        assert len(a) == 1 and a[0]["contract"].endswith("26050 PE")


def test_registered_paper_only():
    d, n = {x.name: x for x in sr.REGISTRY}, 0
    for t in (*W.SECTOR_RULES, M.T_HOLN, M.T_HOLB, F.V6_EVENT[0]["tag"], F.V7_EVENT[0]["tag"]):
        assert d[t].metrics.pfnet > 1 and d[t].metrics.n_trades >= 30 and "ACTIVE paper plan" in d[t].notes and d[t].entry_fn is None
        n += 1
    assert n == 11 and all(r["be"] is None and r["atr_k"] == 4.0 for t, r in W.RULES.items() if t in W.SECTOR_RULES)
