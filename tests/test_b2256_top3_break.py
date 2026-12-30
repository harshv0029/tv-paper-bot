"""B-2256: top 3 of the morning's buying and selling, same-day buy and short engines."""
import datetime as dt
import json
from contextlib import closing

import pandas as pd
import pytest

import main
import paper_hold
import strategy_registry as sr
import top3_break as T

DAY = "2026-12-30"


def bar(o, c, v=1000.0, pad=0.1):
    return (o, max(o, c) + pad, min(o, c) - pad, c, v)


def a_day(move=0.01, v=1000.0, n=6):
    """n candles moving by `move` in all; candle 3 is the big one."""
    st = 100.0 * move / 6
    d = {b: bar(100 + st * b, 100 + st * (b + 1), v * (3 if b == 3 else 1)) for b in range(n)}
    d[0] = d[0][:4] + (0.0,)
    return d


# ------------------------------------------------------------------------------------------------------------------- rules
def test_score_is_value_against_usual_times_move_and_ignores_the_first_candle():
    d = a_day(0.01)
    v = T.early_value(d)
    assert T.score(d, [v / 2] * 10) == pytest.approx(2 * (d[5][3] / d[0][0] - 1))
    big = dict(d)
    big[0] = big[0][:4] + (9e9,)
    assert T.early_value(big) == v
    assert T.score(d, [v] * 2) is None and T.score({k: x for k, x in d.items() if k != 5}, [v] * 10) is None
    assert T.score(d, [1.0] * 5 + [v] * 10) == pytest.approx(d[5][3] / d[0][0] - 1)   # the last 10 days only


def test_select_three_each_way_and_none_on_a_thin_list():
    sc = {f"S{i}": (i - 60) / 100 for i in range(121)}
    got = T.select(sc)
    assert {k for k, v in got.items() if v == "long"} == {"S118", "S119", "S120"} and {k for k, v in got.items() if v == "short"} == {"S0", "S1", "S2"}
    assert T.select({k: abs(v) + 1 for k, v in sc.items()}) and "short" not in T.select({k: abs(v) + 1 for k, v in sc.items()}).values()
    assert T.select({k: sc[k] for k in list(sc)[:99]}) == {}


def test_signal_only_on_a_fresh_break_of_the_biggest_candle():
    d = {b: bar(100, 100) for b in range(12)}
    d[3] = (100, 101, 99, 100, 9000.0)
    d[8] = bar(100, 101.5)
    d[9], d[10] = bar(101.5, 101.6), bar(101.6, 101.8)
    now = lambda k: T.OPEN_MIN + 5 * (k + 1)  # noqa: E731
    assert T.signal(d, "long", now(7)) is None
    assert T.signal(d, "long", now(8)) == {"bar": 8, "block_high": 101, "block_low": 99}
    assert T.signal(d, "long", now(9))["bar"] == 8 and T.signal(d, "long", now(10)) is None       # one candle late is the limit
    assert T.signal(d, "short", now(8)) is None
    d[8] = bar(100, 98.5)
    assert T.signal(d, "short", now(8))["bar"] == 8
    assert T.signal(d, "short", T.ENTRY_LAST_MIN) is None and T.signal(d, "short", T.RANK_MIN - 1) is None


def test_no_look_ahead():
    d = {b: bar(100, 100) for b in range(12)}
    d[3] = (100, 101, 99, 100, 9000.0)
    d[8] = bar(100, 101.5)
    later = dict(d)
    later[11] = (100, 200, 50, 60, 9e9)
    assert T.signal(d, "long", T.OPEN_MIN + 45) == T.signal(later, "long", T.OPEN_MIN + 45)


def test_the_list_is_built_once_after_0945_and_waits_for_the_candles():
    T.STATE["day"] = None
    syms = [f"S{i}" for i in range(120)]
    asked = {"full": False}

    def load(s, period):
        i = int(s[1:])
        old = {f"2026-12-{d:02d}": a_day(0.0) for d in range(10, 26)}
        return old if period == "1mo" else {DAY: a_day((i - 60) / 1000, n=6 if asked["full"] or i % 2 else 5)}
    assert not T.ensure(DAY, 9 * 60 + 25, syms, load, thread=False) and T.STATE["hist_done"] and len(T.STATE["hist"]["S0"]) == 10
    assert not T.ensure(DAY, 9 * 60 + 40, syms, load, thread=False)
    assert not T.ensure(DAY, 9 * 60 + 46, syms, load, thread=False) and T.STATE["selected"] == {}      # half the candles are missing
    asked["full"] = True
    assert not T.ensure(DAY, 9 * 60 + 47, syms, load, thread=False) and T.STATE["tries"] == 1            # not again within a minute
    T.STATE["next"] = 0.0
    assert T.ensure(DAY, 9 * 60 + 47, syms, load, thread=False)
    assert sorted(T.STATE["selected"].items()) == [("S0", "short"), ("S1", "short"), ("S117", "long"), ("S118", "long"), ("S119", "long"), ("S2", "short")]
    for _ in range(20):
        T.STATE["next"] = 0.0
        T.ensure("2026-12-31", 9 * 60 + 20, [], load, thread=False)
    assert T.STATE["selected"] == {} and not T.STATE["ready"] and T.STATE["tries"] == T.MAX_TRIES


def test_days_of_reads_ist_candles():
    t = pd.DatetimeIndex(pd.date_range("2026-12-30 03:45", periods=3, freq="5min", tz="UTC"))
    df = pd.DataFrame({"Open": [1, 2, 3], "High": [1, 2, 3], "Low": [1, 2, 3], "Close": [1, 2, 3], "Volume": [0, float("nan"), 5]})
    assert T.days_of(df, t.tz_convert("Asia/Kolkata")) == {DAY: {0: (1, 1, 1, 1, 0), 1: (2, 2, 2, 2, 0), 2: (3, 3, 3, 3, 5)}}


# ------------------------------------------------------------------------------------------------------------------ engines
@pytest.fixture
def eng(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    st = {"viable": True, "ltp": 101.6}
    now = dt.datetime(2026, 12, 30, 10, 0, 20)
    monkeypatch.setattr(main, "ist_now", lambda: now)
    monkeypatch.setattr(main, "ist_midnight_epoch", lambda n: 0.0)
    monkeypatch.setattr(main, "_is_strategy_viable_for_real_money", lambda t, **k: st["viable"])
    monkeypatch.setattr(main, "_liquidity_gate", lambda df: (True, ""))
    monkeypatch.setattr(main, "_likely_lower_circuit_locked", lambda df, d: False)
    monkeypatch.setattr(main, "_is_t1_restricted", lambda c, s: False)
    monkeypatch.setattr(main, "_chan_completed_frame", lambda d, i, now_utc=None: d)
    import kotak_live_feed
    monkeypatch.setattr(kotak_live_feed, "get_live_tick", lambda s: {"ltp": st["ltp"], "trading_symbol": "X-EQ"} if st["ltp"] else None)
    T.STATE.update(day=DAY, hist_done=True, ready=True, busy=False, selected={"UP.NS": "long", "DN.NS": "short"})
    yield st
    T.STATE["day"] = None


def frame(side, breaks=True):
    g = 1 if side == "long" else -1
    d = {b: bar(100, 100) for b in range(9)}
    d[3] = (100, 101, 99, 100, 9000.0)
    if breaks:
        d[8] = bar(100, 100 + 1.5 * g)
    t = pd.DatetimeIndex(pd.date_range("2026-12-30 03:45", periods=9, freq="5min", tz="UTC"))
    return pd.DataFrame({n: [d[b][i] for b in range(9)] for i, n in enumerate(("Open", "High", "Low", "Close", "Volume"))}), t


def enter(symbol, side, breaks=True, **kw):
    df, t = frame(side, breaks)
    with closing(main.get_db()) as c:
        r = main._top3_try_entry(c, symbol, df, t, side, float(df["Close"].iloc[-1]), DAY, 600, "5m", 90_000.0, 1.0, 1.0, "INR", {}, **kw)
        rows = {tb: [dict(x) for x in c.execute(f"SELECT * FROM {tb}")] for tb in ("signal_state", "signal_state_short", "trades")}
    return r, rows


def test_long_entry_row_has_a_fixed_1pct_stop_and_the_risk_size(eng):
    r, rows = enter("UP.NS", "long")
    p = rows["signal_state"][0]
    assert r["action_taken"] == "entered_long" and p["strategy"] == T.TAG_LONG and p["stop_loss"] == pytest.approx(101.6 * 0.99)
    assert p["qty"] == int(45_000 * 0.01 / 1.016) and p["exit_legs_json"] is None and rows["trades"][0]["action"] == "buy"
    assert p["qty"] * (p["entry_price"] - p["stop_loss"]) <= 450
    with closing(main.get_db()) as c:
        c.execute("DELETE FROM signal_state")
        c.commit()
    assert enter("UP.NS", "long")[0] is None                              # one trade a stock and day


def test_short_entry_row(eng):
    eng["ltp"] = 98.4
    r, rows = enter("DN.NS", "short")
    p = rows["signal_state_short"][0]
    assert r["action_taken"] == "entered_short" and p["strategy"] == T.TAG_SHORT and p["stop_loss"] == pytest.approx(98.4 * 1.01) and p["target"] < 2


@pytest.mark.parametrize("why", ["other_side", "not_listed", "no_break", "no_tick", "back_inside", "gate", "risk_cap", "held"])
def test_no_entry(eng, why):
    kw, sym, side, br = {}, "UP.NS", "long", True
    if why == "other_side":
        sym = "DN.NS"
    elif why == "not_listed":
        sym = "ZZ.NS"
    elif why == "no_break":
        br = False
    elif why == "no_tick":
        eng["ltp"] = None
    elif why == "back_inside":
        eng["ltp"] = 100.5
    elif why == "gate":
        eng["viable"] = False
    elif why == "risk_cap":
        kw = {"agg_blocked": True}
    else:
        with closing(main.get_db()) as c:
            c.execute("INSERT INTO signal_state_short (symbol, day, status, entry_price, stop_loss, initial_stop_loss, target, qty, entry_ts, fx_to_inr, interval) "
                      "VALUES ('UP.NS', ?, 'short', 100, 101, 101, 1, 1, 1, 1, '5m')", (DAY,))
            c.commit()
    r, rows = enter(sym, side, br, **kw)
    assert r is None and rows["signal_state"] == [] and rows["trades"] == []


def test_exits_stop_and_the_bots_flatten_times():
    row = {"strategy": T.TAG_LONG, "stop_loss": 99.0, "entry_price": 100.0}
    assert main._top3_long_manage(row, 700, 99.5, False) is None and main._top3_long_manage(row, 700, 99.0, False) == "stop_hit"
    assert main._top3_long_manage(row, 910, 105, False) == "flatten_1515" and main._top3_long_manage(row, 700, 105, True) == "daily_loss_cap_hit"
    row = {"strategy": T.TAG_SHORT, "stop_loss": 101.0, "entry_price": 100.0, "entry_ts": 1}
    m = lambda mins, px: main._chan_short_manage(None, "X.NS", row, None, None, "5m", mins, px, False)  # noqa: E731
    assert m(700, 100.5) is None and m(700, 101.0) == "stop_hit" and m(889, 100) is None and m(890, 100) == "flatten_1515"


def test_tags_are_in_every_same_day_set_and_pass_the_live_gate():
    assert T.TAG_LONG in main.CHAN_INTRADAY_LONG_TAGS and T.TAG_SHORT in main.CHAN_INTRADAY_SHORT_TAGS
    names = {d.name: d for d in sr.REGISTRY}
    res = json.load(open("docs/backtest_data/top3_break_replay_run_20261229.json"))["results"]
    for t in T.TAGS.values():
        assert main._STRATEGY_TAG_TO_REGISTRY_NAME[t] == t and t not in main.REPLAY_OWED_TAGS
        assert res[t]["pfnet_at_0d17"] > 1 and res[t]["n"] >= 50 and names[t].metrics.pfnet == res[t]["pfnet"]
    # the live gate judges at the 0.10% same-day cost: shorts pass View 1's 1.23, longs stay just under it
    assert sr.repriced_pfnet(names[T.TAG_SHORT].metrics, 0.10) > 1.23 > sr.repriced_pfnet(names[T.TAG_LONG].metrics, 0.10) > 1.2
    src = open(paper_hold.__file__).read()
    assert "m._top3.TAG_LONG" in src and "m._top3.TAG_SHORT" in src


def test_real_entry_functions_know_the_cutoff():
    src = open(main.__file__).read()
    assert src.count("strategy_tag == _top3.TAG_LONG") == 1 and src.count("strategy_tag == _top3.TAG_SHORT") == 1
    assert src.count("_top3_try_entry(conn, symbol, df, ts_utc, \"") == 2
