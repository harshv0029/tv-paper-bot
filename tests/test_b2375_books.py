"""B-2374 to B-2377 (user 2027-01-02, "check till book 68"): book_rules.py on stock futures and shares, book_index.py on NIFTY and BANKNIFTY."""
import datetime as dt
import json
import os
from contextlib import closing

import numpy as np
import pandas as pd
import pytest

import book_index as X
import book_rules as R
import book_shares as K
import fo_directional as D
import main
import market_day as M
import oi_washout as W
from tests.test_b2267_market_day import TODAY, _prices_for_all, _real, eng, step  # noqa: F401

ROOT = os.path.dirname(os.path.abspath(main.__file__))
DATA = os.path.join(ROOT, "docs", "backtest_data")


def load(name):
    return json.load(open(os.path.join(DATA, name)))


# ------------------------------------------------------------------------------------------------------------- stock rules
def bars(closes, last=(), sym="BEL", end="2026-12-08"):
    """Quiet candles along `closes`, then the (o, h, l, c, v) candles of `last`."""
    n = len(closes) + len(last)
    rows = [(c, c * 1.005, c * .995, c, 1e6) for c in closes] + list(last)
    return pd.DataFrame(rows, columns=list("ohlcv")).assign(sym=sym, ts=pd.bdate_range(end=end, periods=n), adj=lambda d: d.c)


def found(df, day="2026-12-08"):
    got = R.lists({s: {"sym": s, "close": 100.0, "atr": 2.0} for s in df["sym"].unique()}, df, day)
    return {k for k, v in got.items() if v}


STEEP = list(np.linspace(20, 100, 280))
RISE, FALL = list(np.linspace(80, 100, 280)), list(np.linspace(140, 100, 280))


def test_up_3_percent_to_a_20_day_high_needs_volume():
    assert "b60_up3break" in found(bars(RISE, [(100, 104.5, 100, 104, 2e6)]))
    assert "b60_up3break" not in found(bars(RISE, [(100, 104.5, 100, 104, 1e6)])) and "b60_up3break" not in found(bars(FALL, [(100, 104.5, 100, 104, 2e6)]))
    d = bars(RISE, [(100, 104.5, 100, 104, 2e6)])
    d.loc[d.index[-1], "v"] = np.nan                                   # filled from the exchange file: no volume, no signal, no error
    assert "b60_up3break" not in found(d)


def test_a_5_percent_fall_goes_to_the_list_of_its_trend():
    f = (100, 100, 93.5, 94, 1e6)
    a, b = found(bars(FALL, [f])), found(bars(STEEP, [f]))
    assert "b66_fall5_down" in a and "b66_fall5_up" not in a and "b66_fall5_up" in b and "b66_fall5_down" not in b


def test_gap_down_filled_and_third_gap():
    assert "b60_gapfill" in found(bars(FALL, [(96, 100.2, 95.9, 100, 1e6)])) and "b60_gapfill" not in found(bars(FALL, [(96, 99, 95.9, 98.5, 1e6)]))
    g = [(97, 97.5, 96.5, 97, 1e6), (94, 94.5, 93.5, 94, 1e6), (91, 91.5, 90.5, 91, 1e6)]
    assert {"b38_threegaps", "b38_threegaps_down"} <= found(bars(FALL, g)) and "b38_threegaps" not in found(bars(FALL, g[:2]))


def test_first_touch_of_the_20_day_average():
    d = bars(RISE[:-1] + [101, 102, 103], [(101, 101, 97.5, 100.5, 1e6)])
    assert "b68_touch20" in found(d) and "b68_touch20" not in found(bars(RISE[:-1] + [101, 102, 103], [(103, 103.5, 102.5, 103, 1e6)]))


def test_upper_wick_short_only_in_a_falling_share():
    w = (100, 104, 99.8, 100, 1e6)
    assert "b65_wick_short" in found(bars(FALL, [w])) and "b65_wick_short" not in found(bars(RISE, [w]))


def test_a_share_without_the_days_candle_or_a_year_of_them_is_left_out():
    a, b = bars(FALL, [(100, 100, 93.5, 94, 1e6)]), bars(FALL[-100:], [(100, 100, 93.5, 94, 1e6)], "NEW")
    late = bars(FALL, [(100, 100, 93.5, 94, 1e6)], "LATE", "2026-12-07")
    got = R.lists({s: {"sym": s} for s in ("BEL", "NEW", "LATE")}, pd.concat([a, b, late]), "2026-12-08")
    assert [r["sym"] for r in got["b66_fall5_down"]] == ["BEL"] and "book 66" in got["b66_fall5_down"][0]["why"]
    with pytest.raises(ValueError):
        R.lists({"NEW": {"sym": "NEW"}}, b, "2026-12-08")


def test_a_sell_rule_is_the_buy_rule_on_the_mirrored_chart():
    d = bars(RISE, [(100, 104.5, 100, 104, 2e6)])
    o, h, l, c, v = (d.set_index("ts")[[k]].rename(columns={k: "BEL"}) for k in "ohlcv")  # noqa: E741
    a, b = R._short(*(np.log(x) for x in (o, h, l, c)), v), R._short(*(np.log(x * 3) for x in (o, h, l, c)), v)
    assert all((a[k] == b[k]).all().all() for k in a)                  # the price level does not matter


def test_futures_rules_are_wired_with_the_numbers_of_the_replay():
    rows = {r["tag"]: r for r in load("b2375_books_20270102.json")["rows"]}
    assert set(rows) == set(R.FUT) and set(R.FUT) <= set(W.BOOK_TAGS) and len(R.FUT) == 15
    for t, (key, k, hold, tg, sd) in R.FUT.items():
        r, x = rows[t], W.RULES[t]
        assert (r["k"], r["hold"], r["dir"]) == (k, hold, "long" if sd > 0 else "short") and r["pfnet"] > 1.23 and r["pfnet"] > r["same_day_others_pf"]
        assert (x["key"], x["atr_k"], x["hold"], x.get("target_r"), x["side"]) == (key, k, hold, tg, sd) and key in R.SAY
        d = main._registry_entry(t)
        assert d.metrics.pfnet == pytest.approx(r["pfnet"]) and "real money" in d.notes and main._STRATEGY_TAG_TO_REGISTRY_NAME[t] == t
    assert set(R.FUT) <= set(main._fno_view_backtest_stats(8))


def test_share_rules_are_wired_with_the_numbers_of_the_replay():
    rows = load("b2376_books_shares_20270102.json")["shares"]
    assert set(rows) == set(R.SHARE) and set(R.SHARE) <= set(K.SWING)
    for t, r in rows.items():
        assert main._registry_entry(t).metrics.pfnet == pytest.approx(r["pf80"]) and r["pf80"] > 1 and r["pf80"] > r["others80"] and R.SHARE[t] in K.SAY


def test_share_list_has_the_new_rules_and_survives_short_histories(monkeypatch, capsys):
    monkeypatch.setattr(K, "STATE", {"key": None, "lists": {}})
    d = bars(STEEP, [(100, 100, 93.5, 94, 1e6)], end="2027-01-01")
    f = pd.DataFrame({"Date": d.ts.dt.strftime("%Y-%m-%d"), "Open": d.o, "High": d.h, "Low": d.l, "Close": d.c, "Volume": d.v})
    li = K.todays({"AAA.NS": f}, "2027-01-01", "2027-01-04")
    s, a, why = li["book66_share__fall5pct_uptrend__long__1d__atr4d0_h20__v1"][0]
    assert s == "AAA.NS" and a > 0 and "fell 5%" in why and set(li) == set(K.SWING)
    li = K.todays({"AAA.NS": f.tail(80)}, "2027-01-01", "2027-01-05")
    assert all(v == [] for t, v in li.items() if t in R.SHARE) and "not judged" in capsys.readouterr().out


# ------------------------------------------------------------------------------------------------------------- index rules
def idx(closes, last=(), end="2026-12-29"):
    d = bars(closes, [(*x, 0) for x in last], end=end).set_index("ts")
    return d[list("ohlc")]


def hit(d, tnx=None):
    e = X.events(d, tnx).iloc[-1]
    return set(e.index[e])


def test_index_events():
    up = list(np.linspace(20000, 25000, 300))
    assert "fall_long" in hit(idx(up, [(25000, 25000, 24200, 24300)])) and "fall_long" not in hit(idx(up[::-1], [(20000, 20000, 19300, 19400)]))
    assert "turn_short" in hit(idx(up, [(25000, 25100, 24950, 25100), (25100, 25300, 25100, 25300), (25250, 25250, 25150, 25200)]))
    top = (25000, 25200, 24950, 25000)
    assert "false_high_short" in hit(idx(up, [top, (25000, 25050, 24900, 25000), (25000, 25300, 24900, 24950)]))
    d = idx(up, [(25000, 25100, 24900, 25050)], end="2026-12-29")      # a Tuesday that closed up
    assert "gap_tuesday_short" in hit(d) and "gap_tuesday_short" not in hit(d.iloc[:-1])


def test_moon():
    days = pd.date_range("2026-12-01", "2027-03-01")
    a = X.moon_age(days)
    new = [f"{d:%Y-%m-%d}" for d in days[(a < 1).to_numpy()]]
    assert new == ["2026-12-09", "2027-01-08", "2027-02-06"] or len(new) == 3      # true new moons: 9-Dec, 7-Jan, 6-Feb
    e = X.events(idx(list(np.linspace(20000, 25000, 400)), end="2027-01-08"))
    d = e.index[e["moon_short"]]
    assert all(25.5 < X.moon_age(pd.DatetimeIndex([x])).iloc[0] <= 27.6 for x in d) and len(d) >= 5 and not e["moon_long"].any()


def test_yield_rule_needs_the_yield():
    c = list(np.linspace(20000, 26000, 280)) + list(np.linspace(26000, 24500, 12)) + [24900, 25100]
    d = idx(c)
    y = pd.Series(np.linspace(5, 4, len(d)), d.index)
    days = [i for i in range(-3, 0) if "rsi_yield_long" in hit(d.iloc[:len(d) + i + 1], y)]
    assert len(days) == 1 and not X.events(d, -y)["rsi_yield_long"].tail(3).any() and not X.events(d)["rsi_yield_long"].any()


def test_every_index_rule_has_the_numbers_of_the_replay():
    res = load("b2377_books_index_20270102.json")["results"]
    assert set(res) == set(X.INDEX) and set(X.INDEX) <= set(M.INDEX) and len(X.INDEX) == 23
    for t, r in X.INDEX.items():
        d = main._registry_entry(t)
        assert res[t]["pfnet"] > 1 and d.metrics.pfnet == res[t]["pfnet"] and r["atr_k"] > 0 and r["event"] in M.SAY and main._STRATEGY_TAG_TO_REGISTRY_NAME[t] == t
        if r["put"]:                                                   # a put only where the put itself passes View 1's 1.23, on 30 trades or more
            assert not r["hold"] and res[t]["put"]["pfnet"] >= 1.23 and res[t]["put"]["n"] >= 30 and main._option_pool_allows(t, "put")
    assert not [t for t, r in X.INDEX.items() if r["hold"] and r["put"]]    # B-2045: no bought option overnight


@pytest.fixture
def books(eng, monkeypatch):  # noqa: F811
    got = {"events": set(), "atr_pct": {"NIFTY": 1.0, "BANKNIFTY": 1.2}, "high3": {"NIFTY": 100.0, "BANKNIFTY": 100.0}}
    monkeypatch.setattr(M, "book_daily", lambda m, t: M._roll(t) or M.STATE.setdefault("book", {}).update(got=got) or got)
    return got


MOON = "book67_idx__beforenewmoon_bull_nifty__short__1d__atr1d5_sameday__v1"
TURN, FALLN, GAP = ("book64_idx__turndown_bull_nifty__short__1d__atr1_sameday__v1", "book66_idx__fall2d5pct_bull_nifty__long__1d__atr4_h10__v1",
                    "book58_idx__gapover3dhigh_wed_nifty__short__1d__atr1_sameday__v1")


def test_an_index_rule_opens_with_a_stop_from_yesterdays_range(eng, books, monkeypatch):  # noqa: F811
    asked = []
    monkeypatch.setattr(M, "real_open", lambda m, c, tag, r, now: asked.append((tag, r["stop"])))
    books["events"] = {"turn_short:NIFTY", "fall_long:NIFTY"}
    assert step(eng, 558)[0] == 0
    n, rows = step(eng, 565)
    by = {r["tag"]: r for r in rows}
    px = by[TURN]["fut_entry"]
    assert n == 2 and set(by) == {TURN, FALLN} and sorted(asked) == sorted([(TURN, 1.0), (FALLN, 4.0)])
    assert json.loads(by[TURN]["state"])["stop"] == pytest.approx(px * 1.01) and json.loads(by[FALLN]["state"])["stop"] == pytest.approx(px * .96)
    x = lambda t, p, h, d=30: M.exit_reason(main, by[t], p, dt.datetime(2026, 12, d, h, 16))  # noqa: E731
    assert x(TURN, px, 12) is None and x(TURN, px * 1.011, 12) == "stop_1atr" and x(TURN, px, 15) == "same_day_1515" and x(FALLN, px * .95, 12, 31) == "stop_4atr"
    M.STATE["done"].clear()
    assert step(eng, 566)[0] == 0                                      # a restart does not open it twice


def test_gap_rule_waits_for_a_price_over_the_3_day_high(eng, books, monkeypatch):  # noqa: F811
    monkeypatch.setattr(M, "real_open", lambda *a: None)
    books["events"] = {"gap_tuesday_short:NIFTY"}
    eng["idx"] = 99.5
    assert step(eng, 565)[0] == 0 and GAP in M.STATE["done"] and any(s["reason"] == "skipped_not_over_the_3_day_high" for s in main._FNO_FUT_SKIPS)
    M.STATE["done"].clear()
    eng["idx"] = 100.5
    assert step(eng, 566)[0] == 1


def test_put_stands_in_only_where_the_put_was_tested(eng, monkeypatch):  # noqa: F811
    monkeypatch.setitem(M.INDEX, MOON, dict(M.INDEX[MOON], stop=1.0))
    monkeypatch.setitem(M.INDEX, GAP, dict(M.INDEX[GAP], stop=1.0))
    c = _real(eng, monkeypatch, "shares", MOON)
    assert c["got"] == "put_asked" and c["put"][0][1]["index_stop"] == pytest.approx(98.5 * 1.01) and c["open"] == []
    c = _real(eng, monkeypatch, "shares", GAP)
    assert c["got"] == "skipped_future_limits" and c["put"] == []
    c = _real(eng, monkeypatch, "future", MOON)
    assert c["got"] == "placed" and c["open"][0]["stop"] == pytest.approx(25250)


def test_missing_bank_candle_is_asked_again_and_a_missing_yield_is_not_fatal(monkeypatch):
    days = pd.bdate_range(end="2026-12-29", periods=300)
    f = pd.DataFrame({"Date": days.strftime("%Y-%m-%d"), "Open": 100.0, "High": 101.0, "Low": 99.0, "Close": np.linspace(90, 100, 300)})
    state, notes = {"bank": False}, []

    def ohlc(s, p, i):
        if s == "^TNX":
            raise RuntimeError("no data")
        return f.iloc[:-1] if s == "^NSEBANK" and not state["bank"] else f
    m = type("m", (), {"fetch_ohlc": staticmethod(ohlc), "_prev_regular_session": staticmethod(lambda t: "2026-12-29"),
                       "_remark": staticmethod(lambda *a, **k: notes.append(a[2]))})
    monkeypatch.setattr(M, "STATE", {"day": None})
    assert M.book_daily(m, TODAY) is None and notes == ["skipped_daily_candle_missing"]
    state["bank"] = True
    assert M.book_daily(m, TODAY) is None                              # not before a minute has passed
    M.STATE["book"]["next"] = 0
    got = M.book_daily(m, TODAY)
    assert set(got["atr_pct"]) == {"NIFTY", "BANKNIFTY"} and got["atr_pct"]["NIFTY"] == pytest.approx(2.0, abs=.1) and "no US yield" in M.STATE["book"]["note"]


def test_stop_text_and_the_real_leg_is_governed():
    src = open(os.path.join(ROOT, "main.py")).read()
    assert "xATR stop on the index future, fixed" in src
    now = type("m", (), {"ist_now": staticmethod(lambda: dt.datetime(2026, 12, 30, 15, 16)), "_nse_regular_trading_day": staticmethod(main._nse_regular_trading_day)})
    r = {"strategy_tag": TURN, "day": TODAY, "expiry": "2027-01-26", "src": "mday", "state": "open", "kind": "future", "underlying": "NIFTY"}
    assert D._must_close(now, r).startswith("same-day rule") and D._must_close(now, dict(r, strategy_tag=FALLN)) is None


def test_the_view_pages_know_the_rules():
    with closing(main.get_db()):
        pass
    tags = [v["tag"] for v in W.VARIANTS + M.VARIANTS if v["view"] == 8]
    assert set(R.FUT) | set(X.INDEX) <= set(tags) and len(tags) == len(set(tags))
