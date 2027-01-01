"""B-2352 to B-2354 (user 2027-01-01, books 13 to 16): View 7's option structures and View 8's two candle rules. Paper only."""
import datetime as dt
import json
import re
from contextlib import closing
from pathlib import Path

import pandas as pd
import pytest

import fno_book_paper as B
import fno_multileg as fml
import fno_ratio_paper as P
import main
import oi_washout as W
import strategy_registry as sr
from tests.test_b2123_oi_washout import SIG, env, step  # noqa: F401

VAR = {v["kind"]: v for v in B.variants()}
E4, E15, E30 = dt.date(2027, 1, 5), dt.date(2027, 1, 14), dt.date(2027, 1, 28)
DAY = dt.datetime(2026, 12, 31, 15, 2)


@pytest.fixture
def k(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "b.db"))
    main.init_db()
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda **kw: None)
    st = {"spot": 25300.0, "now": DAY, "vol": 65 * 500, "dead": set(), "iv": 0.20, "closes": [24000 + 12.0 * i + (60 if i % 2 else -60) for i in range(100)]}
    rows = [(e, float(x), cp, f"{e:%y%m%d}{x}{cp}", 65) for e in (E4, E15, E30) for x in range(22000, 28650, 50) for cp in ("CE", "PE")]
    by = {r[3]: r for r in rows}

    def quotes(tokens, seg):
        out = {}
        for t in tokens:
            e, x, cp = by[t][:3]
            out[t] = {} if t in st["dead"] else {"ltp": max(0.05, round(P.bs(st["spot"], x, P.years_left(st["now"], e), st["iv"], cp), 2)), "last_volume": st["vol"]}
        return out
    monkeypatch.setattr(main, "_fno_kotak_contracts", lambda u: (rows, None) if u == "NIFTY" else ([], None))
    monkeypatch.setattr(main, "_FNO_KOTAK_CONTRACTS", {"NIFTY": {"segment": "nse_fo", "rows": rows}})
    monkeypatch.setattr(main, "_fno_kotak_spot", lambda u: (st["spot"], 0.0))
    monkeypatch.setattr(main, "_fno_kotak_quote_rows", quotes)
    monkeypatch.setattr(main, "fetch_ohlc", lambda s, p, i: pd.DataFrame({"Date": pd.bdate_range(end="2026-12-30", periods=len(st["closes"])), "Close": st["closes"]}))
    monkeypatch.setattr(B, "_ST", {"last_ts": 0.0, "day": None, "tries": {}, "turns": {}, "stats": {}})
    return st


def run(st, now=None):
    st["now"] = now or st["now"]
    with closing(main.get_db()) as c:
        return B.tick(main, c, now=st["now"], now_ts=1.8e9 + st["now"].timestamp() % 1e7, force=True)


def row(kind):
    with closing(main.get_db()) as c:
        r = c.execute("SELECT * FROM fno_ml_paper_trades WHERE tag = ?", (VAR[kind]["tag"],)).fetchall()
    return dict(r[-1]) if r else None


def legs(kind):
    return [(x["side"], x["option_type"], x["strike"]) for x in json.loads(row(kind)["legs"])]


def test_opens_every_structure_once_with_strikes_in_straddles(k):
    assert run(k, DAY.replace(hour=14, minute=59)) == [] and run(k, DAY.replace(minute=13)) == []
    run(k, DAY)
    assert run(k, DAY.replace(minute=4)) == []                       # the same rows, not a second set
    assert {x for x in VAR if row(x)} == {x for x, v in VAR.items() if v["filter"] not in ("pop5", "dip5")}
    m = json.loads(row("putladder4")["entry_meta"])
    s, near = m["straddle"], lambda x: round(x / 50) * 50
    got = legs("putladder4")
    assert [g[:2] for g in got] == [(1, "PE"), (-1, "PE"), (-1, "PE")]
    assert abs(got[0][2] - 25300) <= 50 and abs(got[1][2] - near(25300 - s / 2)) <= 50 and abs(got[2][2] - near(25300 - s)) <= 50
    assert [g[:2] for g in legs("collar30")] == [(1, "FUT"), (1, "PE"), (-1, "CE")] and [g[0] for g in legs("put1x2_30")] == [1, -2]
    assert json.loads(row("putladder4")["entry_meta"])["expiry"] == "2027-01-05" and json.loads(row("revironfly15")["entry_meta"])["expiry"] == "2027-01-14"
    r = row("covcall30")
    lg = json.loads(r["legs"])
    assert r["entry_value"] == pytest.approx(-lg[1]["entry"]) and r["capital_pts"] == pytest.approx(0.16 * 25300)
    assert fml.cost_pts(lg) == pytest.approx(0.0005 * 25300 + 0.008 * lg[1]["entry"], abs=1e-3)


def test_filters(k):
    k["iv"] = 0.02                                                   # options cheaper than the index's own moves
    k["closes"] = [30000 - 12.0 * i + (150 if i % 2 else -150) for i in range(100)]  # and a falling index
    run(k)
    assert {x for x in VAR if row(x)} <= {"putladder4", "hedstrangle4", "revironfly15", "hedstraddle30", "collar30", "covcall30",
                                          "callspreadput30", "callratioput4", "futput30", "put4dip", "jade4dip", "covcallitm4", "riskrev4"}
    why = lambda kind: main._FNO_ML_STATE[VAR[kind]["tag"]]["last_skip"]  # noqa: E731
    assert why("putladder30") == "NIFTY skipped_implied_volatility_not_above_market" and why("strangle30") == "NIFTY skipped_index_not_rising"


def test_one_index_a_minute(k, monkeypatch):
    rows, _e = main._fno_kotak_contracts("NIFTY")
    monkeypatch.setattr(main, "_fno_kotak_contracts", lambda u: (rows, None))
    monkeypatch.setattr(main, "_FNO_KOTAK_CONTRACTS", {u: {"segment": "nse_fo", "rows": rows} for u in B.UNDERLYINGS})
    seen = []
    for i in range(1, 6):
        run(k, DAY.replace(minute=i))
        with closing(main.get_db()) as c:
            seen.append({r[0]: r[1] for r in c.execute("SELECT underlying, COUNT(*) FROM fno_ml_paper_trades GROUP BY underlying")})
    assert [len(x) for x in seen] == [1, 2, 3, 4, 4] and set(seen[-1].values()) == {20}


def test_market_state():
    c = [100 + i * .5 for i in range(60)]
    a = B.state_of(c, 130, 6.0, 130, 30)
    assert a["up"] and a["implied"] == pytest.approx(6 / 130 / .7979 / (30 / 365) ** .5) and a["ivmad"] is True
    assert B.state_of(c, 130, None, None, None)["ivmad"] is None and B.state_of(c[:30], 130, 6, 130, 30) == {} and not B.state_of(c, 100, 6.0, 130, 30)["up"]


def test_daily_exits():
    m = {"base": 100.0, "sessions": 20}
    f = lambda kind, pnl, held: B.daily_exit(VAR[kind], m, pnl, held)  # noqa: E731
    assert f("revironfly15", 50, 1) == "profit_50pct" and f("revironfly15", -50, 1) == "stop_50pct" and f("revironfly15", 49, 5) is None and f("revironfly15", 90, 0) is None
    assert f("putladder30", 0, 9) is None and f("putladder30", 0, 10) == "time_10_sessions" and f("putladder15", 0, 17) == "time_17_sessions"
    assert f("put1x2_30", -100, 2) == "stop_100pct" and f("putladder4", -500, 2) is None


def test_held_over_days_then_closed_on_expiry(k):
    run(k)
    with closing(main.get_db()) as c:                                # View 7's own same-day rules leave them alone
        src = Path(main.__file__).read_text()
        q = re.findall(r"AND structure NOT IN \(([^)]*)\)", src)
        assert len(q) == 2 and all("'bookopt'" in x for x in q)
        assert c.execute("SELECT COUNT(*) FROM fno_ml_paper_trades WHERE status = 'open'").fetchone()[0] == 20
    run(k, dt.datetime(2027, 1, 1, 11, 0))
    assert row("putladder4")["status"] == "open" and "checked" not in json.loads(row("putladder4")["entry_meta"])
    k["spot"] = 24500.0
    run(k, dt.datetime(2027, 1, 5, 15, 9))
    run(k, dt.datetime(2027, 1, 5, 15, 10))
    r = row("putladder4")
    assert (r["status"], r["close_reason"]) == ("closed", "expiry_day_1510") and r["net_pts"] < r["gross_pts"]
    assert row("covcall30")["status"] == "open" and json.loads(row("covcall30")["legs"])[0]["last"] == pytest.approx(-800)


def test_hedge_is_taken_and_dropped(k):
    run(k)
    s = json.loads(row("hedstrangle4")["entry_meta"])["straddle"]
    k["spot"] = round(25300 + .6 * s, 2)
    run(k, dt.datetime(2027, 1, 1, 15, 1))
    lg = json.loads(row("hedstrangle4")["legs"])
    assert len(lg) == 3 and lg[2]["option_type"] == "FUT" and lg[2]["side"] == 1 and len(json.loads(row("hedstraddle30")["legs"])) == 2
    run(k, dt.datetime(2027, 1, 1, 15, 3))
    assert len(json.loads(row("hedstrangle4")["legs"])) == 3         # one check a day
    k["spot"] = 25290.0
    run(k, dt.datetime(2027, 1, 4, 15, 1))
    lg = json.loads(row("hedstrangle4")["legs"])
    assert lg[2]["out"] and lg[2]["last"] == pytest.approx(25290 - lg[2]["ref"]) and len(json.loads(row("hedstrangle4")["entry_meta"])["hedges"]) == 2
    k["spot"] = 26000.0
    run(k, dt.datetime(2027, 1, 4, 15, 20))
    assert json.loads(row("hedstrangle4")["legs"])[2]["last"] == lg[2]["last"]  # a closed future keeps its result


def test_missing_quotes_never_invent_a_price(k):
    k["vol"] = 65
    run(k)
    assert row("putladder4") is None
    k["vol"] = 65 * 500
    run(k, DAY.replace(minute=3))                                    # the second of three tries
    r = row("putladder4")
    k["dead"].add(json.loads(r["legs"])[1]["token"])
    run(k, dt.datetime(2027, 1, 4, 15, 1))
    assert row("putladder4")["status"] == "open" and json.loads(row("putladder4")["entry_meta"]).get("checked") != "2027-01-04"
    run(k, dt.datetime(2027, 1, 6, 10, 0))                            # the bot was down on expiry day
    assert row("putladder4")["close_reason"] == "stale_after_expiry"


def test_registered_with_numbers_and_shown():
    for v in VAR.values():
        d = main._registry_entry(v["tag"])
        assert d.metrics.pfnet > 1 and "fo_book_real.py inside every limit" in d.notes and main._backtest_kpi(v["tag"])["n"] == d.metrics.n_trades
    for t, s in ((W.TAG_SPIKE, "short"), (W.TAG_TWOBAR, "long")):
        assert main._registry_entry(t).metrics.pfnet > 1 and f"__{s}__" in t and next(v for v in W.VARIANTS if v["tag"] == t)["view"] == 8
    assert len({d.name for d in sr.REGISTRY}) == len(sr.REGISTRY)


# ------------------------------------------------------------------------------------------------------------------ View 8
def candles(last, n=30):
    d = pd.bdate_range(end="2026-12-08", periods=n)
    base = [(100.0, 101.0, 99.0, 100.0)] * (n - len(last)) + list(last)
    return pd.DataFrame([dict(sym="BEL", ts=t, o=o, h=h, l=lo, c=c, adj=c) for t, (o, h, lo, c) in zip(d, base)])


def listed(last, **kw):
    r = W.bar_lists({"BEL": {"sym": "BEL", "close": 100.0, "atr": 2.0}}, candles(last, **kw), "2026-12-08")
    return [len(r["spike_short"]), len(r["twobar_long"])]


def test_candle_lists():
    assert listed([(100, 103, 99.8, 100.2)]) == [1, 0]                # spike over the 5-day high, closed back under it
    assert listed([(100, 103, 99.8, 101.5)]) == [0, 0]                # closed above it
    assert listed([(100, 100.6, 99.9, 100.0)]) == [0, 0]              # a narrow day
    assert listed([(100, 100.2, 97, 97.2), (97.3, 100.3, 97.2, 100.1)]) == [0, 1]
    assert listed([(100, 100.2, 97, 97.2), (97.3, 98.6, 97.2, 98.5)]) == [0, 0]       # came back only part of the way
    assert listed([(100, 103, 99.8, 100.2)], n=12) == [0, 0]
    half = candles([(100, 103, 99.8, 100.2)])
    half["adj"] = half["c"] / 2                                       # a later split changes nothing
    assert len(W.bar_lists({"BEL": {"sym": "BEL"}}, half, "2026-12-08")["spike_short"]) == 1
    assert W.bar_lists({"BEL": {"sym": "BEL"}}, half, "2026-12-09") == {"spike_short": [], "twobar_long": []}


def test_spike_short_stop_and_target(env):  # noqa: F811
    env["list"] = {"signal_date": "2026-12-08", "signals": [], "spike_short": [dict(SIG)]}
    r = step(9)
    assert r["tag"] == W.TAG_SPIKE and r["direction"] == "short"
    env["px"]["F1"] = 393.0
    assert step(10)["status"] == "open"
    env["px"]["F1"] = 392.4                                           # 3 x 0.5 x ATR 5 = 7.5
    assert (step(10, 11)["status"], step(10, 11)["close_reason"]) == ("closed", "target_3r")


def test_spike_short_is_stopped(env):  # noqa: F811
    env["list"] = {"signal_date": "2026-12-08", "signals": [], "spike_short": [dict(SIG)]}
    step(9)
    env["px"]["F1"] = 402.6
    assert step(10)["close_reason"] == "stop_0.5atr"


def test_twobar_is_bought_for_twenty_days(env):  # noqa: F811
    env["list"] = {"signal_date": "2026-12-08", "signals": [], "twobar_long": [dict(SIG)]}
    r = step(9)
    assert r["tag"] == W.TAG_TWOBAR and r["direction"] == "long" and W.RULES[r["tag"]]["hold"] == 20 and W.RULES[r["tag"]].get("target_r") is None


def test_no_order_call():
    src = Path(B.__file__).read_text()
    assert not re.search(r"place_\w*order|modify_order|cancel_order|kotak_real|_real_entry|_real_exit", src)
