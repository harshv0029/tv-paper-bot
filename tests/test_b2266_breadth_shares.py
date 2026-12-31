"""B-2266: shares after a broad day: two broad falls -> same-day buy, a 90% rise -> 10-session swing buy."""
import datetime as dt
import json
from contextlib import closing

import numpy as np
import pandas as pd
import pytest

import breadth_shares as B
import main
import paper_hold
import strategy_registry as sr

TODAY, PREV = "2026-12-30", "2026-12-29"
SYMS = [f"S{i:03d}.NS" for i in range(120)]


def frames(last_moves, n=300, syms=SYMS, end=PREV):
    """Flat stocks that alternate +/-, then the given moves on the last days (share of stocks falling, or 'up'). Stock k is k/1000 weaker overnight."""
    days = [str(d.date()) for d in pd.bdate_range(end=end, periods=n)]
    out = {}
    for k, s in enumerate(syms):
        mv = np.where((np.arange(n) + k) % 2 == 0, 0.004, -0.004)
        for j, share in enumerate(last_moves):
            mv[n - len(last_moves) + j] = -0.02 if k < share * len(syms) else 0.02
        c = 100 * np.cumprod(1 + mv)
        pc = np.r_[100, c[:-1]]
        o = pc * (1 + 0.001 * (k - 60) / 60)          # the higher k, the more of the gain comes overnight
        out[s] = pd.DataFrame({"Date": days, "Open": o, "High": np.maximum(o, c) * 1.002, "Low": np.minimum(o, c) * 0.998, "Close": c, "Volume": 1e6})
    return out


def lists(moves, **kw):
    return B.lists_at(B.measures(B.panel(frames(moves, **kw))))


# ------------------------------------------------------------------------------------------------------------------- rules
def test_fall_needs_two_broad_falls_running_and_ranks_by_overnight_less_day_gain():
    li = lists([0.5, 0.75, 0.75])
    assert [r["symbol"] for r in li["fall"]] == SYMS[:5] and li["rise"] == [] and li["down_pct"] == 75.0
    assert lists([0.5, 0.5, 0.75])["fall"] == [] and lists([0.75, 0.69])["fall"] == []
    assert lists([0.75, 0.75, 0.75])["fall"] == []                     # third day: not fresh
    assert lists([0.75, 0.75, 0.5, 0.5, 0.75, 0.75])["fall"] == []      # again within 5 sessions
    assert lists([0.75, 0.75] + [0.5] * 5 + [0.75, 0.75])["fall"]


def test_rise_needs_90_pct_up_and_takes_20_nearest_the_high():
    li = lists([0.05])
    assert len(li["rise"]) == 20 and li["fall"] == [] and li["rise"][0]["score"] >= li["rise"][-1]["score"] and 0.9 < li["rise"][0]["score"] <= 1
    assert lists([0.15])["rise"] == [] and lists([0.05, 0.05])["rise"] == []


def test_no_list_on_few_stocks_or_missing_candles():
    f = frames([0.75, 0.75])
    assert B.lists_for(f, 120, PREV)[0]["fall"]
    old = {s: (d.iloc[:-1] if k < 20 else d) for k, (s, d) in enumerate(f.items())}
    li, why = B.lists_for(old, 120, PREV)
    assert li is None and why == "100 of 120 stocks have the candle of 2026-12-29"
    assert B.lists_for({s: f[s] for s in SYMS[:90]}, 90, PREV)[0] is None


def test_the_same_list_comes_out_of_the_replay_path():
    p = B.measures(B.panel(frames([0.75, 0.75, 0.5])))
    n = len(p["n"])
    assert B.lists_at(p, n - 2)["fall"] and B.lists_at(p, n - 1)["fall"] == []
    cut = {s: d.iloc[:-1] for s, d in frames([0.75, 0.75, 0.5]).items()}
    assert B.lists_at(B.measures(B.panel(cut)))["fall"] == B.lists_at(p, n - 2)["fall"]   # no look-ahead


def test_stops_and_rise_exit():
    assert B.stop_price("fall", 100, 1) == 97.5 and B.stop_price("fall", 100, 4) == 95 and B.stop_price("rise", 100, 4) == 90
    d = [f"2027-01-{x:02d}" for x in range(1, 13)]
    ex = lambda n, low=99.0: B.rise_exit(d[:n], [80.0] + [99.0] * (n - 2) + [low], 99.0, d[0], 90.0)  # noqa: E731
    assert ex(9) is None and ex(10) == "max_hold_timeout" and ex(4, 89.0) == "stop_hit"       # the entry day's low before the buy does not count
    assert B.rise_exit(d[:1], [80.0], 99.0, d[0], 90.0) is None and B.rise_exit(d[:1], [80.0], 99.0, "2027-02-01", 90.0) is None


def test_ensure_builds_once_and_retries_when_candles_are_missing():
    f, calls = frames([0.75, 0.75]), []
    B.STATE["day"] = None
    try:
        assert B.ensure(TODAY, PREV, SYMS, lambda s: calls.append(s) or f[s].iloc[:-1], thread=False) is False
        assert "0 of 120" in B.STATE["note"] and B.ensure(TODAY, PREV, SYMS, lambda s: f[s], thread=False) is False   # waits a minute
        B.STATE["next"] = 0
        assert B.ensure(TODAY, PREV, SYMS, lambda s: f[s], thread=False) and len(B.STATE["lists"]["fall"]) == 5
        n = len(calls)
        assert B.ensure(TODAY, PREV, SYMS, lambda s: calls.append(s), thread=False) and len(calls) == n
    finally:
        B.STATE["day"] = None


# ------------------------------------------------------------------------------------------------------------------ engines
@pytest.fixture
def eng(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    st = {"viable": True, "wired": True, "ltp": 100.0, "real": [], "remarks": [], "open": True}
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 30, 9, 25, 20))
    monkeypatch.setattr(main, "ist_midnight_epoch", lambda n: 0.0)
    monkeypatch.setattr(main, "_is_strategy_viable_for_real_money", lambda t, **k: st["viable"])
    monkeypatch.setattr(main, "_is_strategy_wired", lambda t: st["wired"])
    monkeypatch.setattr(main, "_liquidity_gate", lambda df: (True, ""))
    monkeypatch.setattr(main, "_likely_lower_circuit_locked", lambda df, d: False)
    monkeypatch.setattr(main, "_is_t1_restricted", lambda c, s: False)
    monkeypatch.setattr(main, "_nse_equity_market_open_now", lambda *a, **k: st["open"])
    monkeypatch.setattr(main, "_breadth_symbols", lambda: list(SYMS))
    monkeypatch.setattr(main, "_maybe_place_real_swing_entry", lambda c, s, q, e, sl, t: st["real"].append((s, q, e, sl, t)))
    monkeypatch.setattr(main, "_remark", lambda *a, **k: st["remarks"].append(a))
    import kotak_live_feed
    monkeypatch.setattr(kotak_live_feed, "get_live_tick", lambda s: {"ltp": st["ltp"], "trading_symbol": "X-EQ"} if st["ltp"] else None)
    f = frames([0.75, 0.75])
    B.STATE.update(day=TODAY, ready=True, busy=False, lists=B.lists_for(f, 120, PREV)[0])
    main._SWING_LIVE_PX.clear()
    main._SWING_STALE_DAILY.clear()
    yield st
    B.STATE["day"] = None
    main._SWING_LIVE_PX.clear()


def fall(symbol="S000.NS", mins=565, **kw):
    with closing(main.get_db()) as c:
        r = main._breadth_fall_try_entry(c, symbol, None, 100.0, TODAY, mins, "5m", 90_000.0, 1.0, 1.0, "INR", {}, **kw)
        return r, [dict(x) for x in c.execute("SELECT * FROM signal_state")], [dict(x) for x in c.execute("SELECT * FROM trades")]


def test_fall_entry_row_size_and_one_trade_a_day(eng):
    r, pos, tr = fall()
    p, atr = pos[0], next(x["atr"] for x in B.STATE["lists"]["fall"] if x["symbol"] == "S000.NS")
    assert r["action_taken"] == "entered_long" and p["strategy"] == B.TAG_FALL and p["stop_loss"] == pytest.approx(max(100 - 2.5 * atr, 95))
    assert p["qty"] * (100 - p["stop_loss"]) <= 450 and p["exit_legs_json"] is None and "75% and 75% of 120 stocks fell" in tr[0]["raw_payload"]
    with closing(main.get_db()) as c:
        c.execute("DELETE FROM signal_state")
        c.commit()
    assert fall()[0] is None


@pytest.mark.parametrize("why", ["not_listed", "late", "early", "no_tick", "gate", "risk_cap", "held_short"])
def test_no_fall_entry(eng, why):
    a, kw = {}, {}
    if why == "not_listed":
        a["symbol"] = "S050.NS"
    elif why in ("late", "early"):
        a["mins"] = 615 if why == "late" else 559
    elif why == "no_tick":
        eng["ltp"] = None
    elif why == "gate":
        eng["viable"] = False
    elif why == "risk_cap":
        kw["agg_blocked"] = True
    else:
        with closing(main.get_db()) as c:
            c.execute("INSERT INTO signal_state_short (symbol, day, status, entry_price, stop_loss, initial_stop_loss, target, qty, entry_ts, fx_to_inr, interval) "
                      "VALUES ('S000.NS', ?, 'short', 100, 101, 101, 1, 1, 1, 1, '5m')", (TODAY,))
            c.commit()
    r, pos, tr = fall(**a, **kw)
    assert r is None and pos == [] and tr == []


def rise(f, px=100.0):
    main._SWING_LIVE_PX.update({s: px for s in f})
    with closing(main.get_db()) as c:
        n = main._run_breadth_rise_entries(c, f, 90_000.0, TODAY)
        return n, [dict(x) for x in c.execute("SELECT * FROM signal_state_swing")], [dict(x) for x in c.execute("SELECT * FROM trades")]


def test_rise_buys_nearest_the_high_first_with_its_stop_and_never_twice(eng):
    f = frames([0.05])
    want = [r["symbol"] for r in B.lists_for(f, 120, PREV)[0]["rise"]]
    n, pos, tr = rise(f)
    assert n == len(pos) == len(eng["real"]) == 20 and [r[0] for r in eng["real"]] == want
    s, q, e, sl, t = eng["real"][0]
    atr = B.lists_for(f, 120, PREV)[0]["rise"][0]["atr"]
    assert t == B.TAG_RISE and e == 100 and sl == pytest.approx(100 - 2.5 * atr) and q >= 1 and pos[0]["entry_day"] == TODAY
    assert json.loads(tr[0]["raw_payload"])["signal_day"] == PREV
    with closing(main.get_db()) as c:
        c.execute("DELETE FROM signal_state_swing")
        c.commit()
    assert rise(f)[0] == 0


@pytest.mark.parametrize("why", ["closed", "quiet_day", "not_wired", "no_price", "old_candles"])
def test_no_rise_entry(eng, why):
    f, px = frames([0.5] if why == "quiet_day" else [0.05], end="2026-12-28" if why == "old_candles" else PREV), 100.0
    if why == "closed":
        eng["open"] = False
    elif why == "not_wired":
        eng["wired"] = False
    elif why == "no_price":
        px = 0.0
    elif why == "old_candles":
        B.STATE["ready"] = False        # nor has the day's own list (with it the buy goes on: tests/test_b2301)
    assert rise(f, px)[:2] == (0, []) and eng["real"] == []
    assert (why == "old_candles") == any("skipped_daily_candle_missing" in a for a in eng["remarks"])


def test_tags_are_in_every_set_the_engines_read():
    assert B.TAG_FALL in main.CHAN_INTRADAY_LONG_TAGS and B.TAG_FALL in main.FIXED_STOP_DAY_TAGS and main._top3.TAG_LONG in main.FIXED_STOP_DAY_TAGS
    row = {"strategy": B.TAG_FALL, "stop_loss": 95.0, "entry_price": 100.0}
    assert main._top3_long_manage(row, 700, 95.0, False) == "stop_hit" and main._top3_long_manage(row, 910, 105, False) == "flatten_1515"
    assert main._swing_strategy_stop_level(B.TAG_RISE, 92.0, 3.0, 140.0) == 92.0          # fixed: a rally never moves it
    src, hold = open(main.__file__).read(), open(paper_hold.__file__).read()
    assert "m._brd.TAG_FALL" in hold and src.count("strategy_tag == _brd.TAG_FALL") == 1 and src.count("pos[\"strategy\"] == _brd.TAG_RISE") == 1


def test_registry_rows_are_the_replay_and_clear_the_users_view_1_limits():
    res = json.load(open("docs/backtest_data/breadth_shares_replay_20261230.json"))["results"]
    d = {x.name: x for x in sr.REGISTRY}
    for t in B.TAGS.values():
        assert main._STRATEGY_TAG_TO_REGISTRY_NAME[t] == t and t not in main.REPLAY_OWED_TAGS and d[t].metrics.pfnet == res[t]["pfnet"]
    assert sr.repriced_pfnet(d[B.TAG_FALL].metrics, 0.10) >= 1.23 and d[B.TAG_FALL].metrics.avg_held_hrs <= 144
    assert sr.repriced_pfnet(d[B.TAG_RISE].metrics, 0.35) >= 1.72 and d[B.TAG_RISE].metrics.avg_held_hrs <= 450 and res[B.TAG_RISE]["pfnet"] > 1
