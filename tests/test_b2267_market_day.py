"""B-2267 / B-2268 / B-2269: freefall days, NIFTY higher-high days, NIFTY with India VIX: shares same day, swing buys, one lot of an index future."""
import datetime as dt
import json
import time
from contextlib import closing

import pandas as pd
import pytest

import breadth_shares as B
import fo_directional as D
import main
import market_day as M
import paper_hold
import strategy_registry as sr

TODAY, PREV = "2026-12-30", "2026-12-29"
LOAD_DAILY = M.load_daily
SYMS = [f"S{i:03d}.NS" for i in range(120)]


def moves(down):
    """`down` of the 120 stocks are down, S000 the most; the last stock is the strongest."""
    return {s: (-0.05 + i * 1e-4 if i < down else 0.01 + i * 1e-4) for i, s in enumerate(SYMS)}


# ------------------------------------------------------------------------------------------------------------------- rules
def test_live_events():
    ev = lambda d, n, high=102: M.events_live(moves(d), n, 100, high)  # noqa: E731
    assert ev(108, 98.9) == {"down90", "down80", "nifty_down1"} and ev(96, 99.5) == {"down80"} and ev(95, 99.5) == set()
    assert ev(24, 101) == {"up80"} and ev(36, 103) == {"higher_high70"} and ev(37, 103) == set() and ev(20, 102) == {"up80"}
    assert M.events_live(dict(list(moves(100).items())[:99]), 90, 100, 102) == set() and M.events_live(moves(110), None, 100, 102) == set()


def test_daily_events():
    ev = M.events_daily
    assert ev([100, 100, 100, 100.3], [15, 15, 15, 15.4]) == {"both_up"}
    assert ev([100, 100, 100, 99], [15, 15, 15, 17]) == {"vix_spike"}
    assert ev([100, 100, 100, 101.2], [15, 15, 15, 13.5]) == {"vix_drop", "vix_drop_nifty_up"} and ev([100, 100, 100, 100], [15, 15, 15, 13.5]) == {"vix_drop"}
    assert "both_up3" in ev([100, 99, 100, 101], [15, 15.1, 15.2, 15.3]) and "both_up3" not in ev([100, 99, 99, 99.5], [15, 15.1, 15.2, 15.3])
    assert ev([100, 100, 101], [15, 15, 17]) == set() and ev([100, 100, 100, float("nan")], [15] * 4) == set()


def test_pick_and_stops():
    m = dict(moves(60), BAD=0.6, NONE=None)
    assert M.pick(m, "weak") == SYMS[:5] and M.pick(m, "strong") == SYMS[:-6:-1]
    r = {"side": "long", "k": 1.5}
    assert M.stop_price(r, 100, 2) == 97 and M.stop_price(r, 100, 5) == 95 and M.stop_price(r, 100, 5, capped=False) == 92.5
    assert M.stop_price({"side": "short", "k": 1.5}, 100, 5) == 105


def test_entry_windows_of_the_real_orders():
    assert not M.too_late(M.T_DOWN90, 640) and M.too_late(M.T_DOWN90, 646) and not M.too_late(M.T_DOWN90, 690) and M.too_late(M.T_DOWN90, 830)
    assert not M.too_late(M.T_NVUP, 629) and M.too_late(M.T_NVUP, 630) and not M.too_late("another_rule", 900)


# ------------------------------------------------------------------------------------------------------------------ engines
@pytest.fixture
def eng(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    st = {"viable": True, "ltp": {}, "idx": 98.5, "events": set(), "real": [], "fut_px": 25000.0, "remarks": [], "min": 10 * 60 + 17, "logs": []}
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 30, st["min"] // 60, st["min"] % 60, 20))
    monkeypatch.setattr(main, "ist_midnight_epoch", lambda n: 0.0)
    monkeypatch.setattr(main, "_is_strategy_viable_for_real_money", lambda t, **k: st["viable"])
    monkeypatch.setattr(main, "_viability_verdict", lambda t, *a: (st["viable"], "viable" if st["viable"] else "below_floor"))
    monkeypatch.setattr(main, "_is_strategy_wired", lambda t: True)
    monkeypatch.setattr(main, "_liquidity_gate", lambda df: (True, ""))
    monkeypatch.setattr(main, "_likely_lower_circuit_locked", lambda df, d: False)
    monkeypatch.setattr(main, "_is_t1_restricted", lambda c, s: False)
    monkeypatch.setattr(main, "_nse_equity_market_open_now", lambda *a, **k: True)
    monkeypatch.setattr(main, "_breadth_symbols", lambda: list(SYMS))
    monkeypatch.setattr(main, "_maybe_place_real_swing_entry", lambda c, s, q, e, sl, t: st["real"].append((s, e, sl, t)))
    monkeypatch.setattr(main, "_remark", lambda *a, **k: st["remarks"].append(a))
    monkeypatch.setattr(main, "_log_real_fo_attempt", lambda c, k, s, status, **kw: st["logs"].append((k, s, status, kw.get("detail"))))
    import kotak_live_feed
    ticks = lambda: {**{s: {"ltp": 100 * (1 + v), "trading_symbol": "X-EQ", "updated_at_utc": time.time()} for s, v in st["ltp"].items()},  # noqa: E731
                     "^NSEI": {"ltp": st["idx"], "updated_at_utc": time.time()}, "^NSEBANK": {"ltp": 60000.0, "updated_at_utc": time.time()}}
    monkeypatch.setattr(kotak_live_feed, "get_live_ticks", ticks)
    monkeypatch.setattr(kotak_live_feed, "get_live_tick", lambda s: ticks().get(s))
    monkeypatch.setattr(main, "_fno_fut_legs", lambda: {u: {"future": {"token": u, "lot_size": 65, "expiry": "2027-01-26", "kotak_trading_symbol": u + "27JANFUT"},
                                                            "call": {}, "put": {}} for u in ("NIFTY", "BANKNIFTY")})
    monkeypatch.setattr(main, "_fno_fut_price", lambda tok, now_ts, *a: st["fut_px"])
    monkeypatch.setattr(M, "load_daily", lambda m, today, prev: {"events": st["events"], "close": 100.0, "high": 101.0})
    B.STATE.update(day=TODAY, ready=True, busy=False, lists={"fall": [], "rise": [], "day": PREV,
                                                            "base": {s: {"close": 100.0, "atr": 2.0, "move": v} for s, v in moves(60).items()}})
    M.STATE.clear()
    M.STATE["day"] = None
    main._SWING_LIVE_PX.clear()
    main._SWING_STALE_DAILY.clear()
    yield st
    B.STATE["day"] = None
    M.STATE.clear()
    M.STATE["day"] = None
    main._SWING_LIVE_PX.clear()


def share(symbol, side, mins, **kw):
    with closing(main.get_db()) as c:
        r = main._market_day_try_entry(c, symbol, None, side, 100.0, TODAY, mins, "5m", 90_000.0, 1.0, 1.0, "INR", {}, **kw)
        return r, [dict(x) for x in c.execute(f"SELECT * FROM {'signal_state' if side == 'long' else 'signal_state_short'}")]


def test_freefall_buys_the_five_hardest_hit_once(eng):
    eng["ltp"] = moves(108)
    assert share("S010.NS", "long", 617)[0] is None                       # not one of the five
    r, pos = share("S000.NS", "long", 617)
    p, px = pos[0], 100 * (1 + moves(108)["S000.NS"])
    assert r["action_taken"] == "entered_long" and p["strategy"] == M.T_DOWN90 and p["stop_loss"] == pytest.approx(px - 3) and p["entry_price"] == pytest.approx(px)
    assert p["qty"] * (p["entry_price"] - p["stop_loss"]) <= 450 and p["exit_legs_json"] is None
    assert main._top3_long_manage(p, 700, p["stop_loss"], False) == "stop_hit" and main._top3_long_manage(p, 910, 105, False) == "flatten_1515"
    assert share("S001.NS", "long", 631)[0] is None                        # its 15 minutes are over
    eng["ltp"] = moves(110)
    assert share("S002.NS", "long", 677)[0] is None                        # the event counts once a day


@pytest.mark.parametrize("why", ["quiet", "outside_window", "stale_prices", "gate", "no_nifty", "side"])
def test_no_freefall_buy(eng, why):
    eng["ltp"], mins, side = moves(70 if why == "quiet" else 108), 605 if why == "outside_window" else 617, "short" if why == "side" else "long"
    if why == "stale_prices":
        eng["ltp"] = dict(list(eng["ltp"].items())[:100])
    elif why == "gate":
        eng["viable"] = False
    elif why == "no_nifty":
        eng["idx"] = 0
    assert share("S000.NS", side, mins)[0] is None


def test_vix_and_nifty_up_sells_yesterdays_strongest(eng):
    eng["events"], eng["min"] = {"both_up", "vix_spike"}, 565
    r, pos = share(SYMS[-1], "short", 565)
    assert r["action_taken"] == "entered_short" and pos[0]["strategy"] == M.T_NVUP and pos[0]["stop_loss"] == pytest.approx(103)
    assert main._chan_short_manage(None, SYMS[-1], pos[0], None, None, "5m", 700, 100.0, False) is None
    assert main._chan_short_manage(None, SYMS[-1], pos[0], None, None, "5m", 890, 100.0, False) == "flatten_1515"


@pytest.fixture(autouse=True)
def _prices_for_all(eng):
    eng["ltp"] = {s: 0.0 for s in SYMS}


def test_vix_drop_swing_buys_strongest_with_their_own_hold(eng, monkeypatch):
    eng["events"] = {"vix_drop", "vix_drop_nifty_up"}
    li = B.STATE["lists"]
    monkeypatch.setattr(B, "lists_for", lambda f, n, prev: (li, ""))
    main._SWING_LIVE_PX.update({s: 100.0 for s in SYMS})
    with closing(main.get_db()) as c:
        assert main._run_breadth_rise_entries(c, {s: None for s in SYMS}, 90_000.0, TODAY) == 5       # the 10-session rule takes the five; none twice
        rows = [dict(x) for x in c.execute("SELECT * FROM signal_state_swing")]
    assert {r["strategy"] for r in rows} == {M.T_DROP10} and [x[0] for x in eng["real"]] == SYMS[:-6:-1] and eng["real"][0][2] == 95.0
    d = [f"2027-01-{x:02d}" for x in range(1, 13)]
    ex = lambda n, h: B.rise_exit(d[:n], [99.0] * n, 99.0, d[0], 90.0, h)  # noqa: E731
    assert ex(4, 5) is None and ex(5, 5) == "max_hold_timeout" and ex(9, 10) is None


# ------------------------------------------------------------------------------------------------------- index future in View 8
def step(eng, mins, day=30):
    eng["min"] = mins
    now = dt.datetime(2026, 12, day, mins // 60, mins % 60)
    with closing(main.get_db()) as c:
        n = M.enter(main, c, now)
        c.commit()
        return n, [dict(x) for x in c.execute("SELECT * FROM fno_fut_paper_trades")]


def test_nifty_down_1pct_opens_one_paper_short_and_asks_for_the_real_one(eng, monkeypatch):
    asked = []
    monkeypatch.setattr(M, "real_open", lambda m, c, tag, r, now: asked.append(tag))
    assert step(eng, 610)[0] == 0
    n, rows = step(eng, 617)
    r = rows[0]
    assert n == 1 and r["tag"] == M.T_N1 and r["direction"] == "short" and asked == [M.T_N1] and json.loads(r["state"])["stop"] == pytest.approx(25112.5)
    M.STATE["done"].clear()
    assert step(eng, 618)[0] == 0                                          # a restart does not open it twice
    x = lambda px, h, mi, d=30: M.exit_reason(main, r, px, dt.datetime(2026, 12, d, h, mi))  # noqa: E731
    assert x(25050, 14, 0) is None and x(25113, 14, 0) == "stop_0.45pct" and x(24900, 15, 15) == "same_day_1515" and x(24900, 9, 20, 31) == "stale_prev_day_close"


def test_higher_high_holds_three_sessions(eng, monkeypatch):
    monkeypatch.setattr(M, "real_open", lambda *a: None)
    eng["idx"], eng["ltp"] = 101.5, moves(30)
    n, rows = step(eng, 617)
    assert n == 2 and {r["tag"] for r in rows} == {M.T_HHN, M.T_HHB}
    r = next(r for r in rows if r["tag"] == M.T_HHN)
    x = lambda px, d, mo=12, y=2026, h=15, mi=21: M.exit_reason(main, r, px, dt.datetime(y, mo, d, h, mi))  # noqa: E731
    assert x(25100, 31) is None and x(24774, 31) == "stop_0.9pct" and x(25100, 1, 1, 2027) == "time_3d" and x(25100, 1, 1, 2027, 11) is None


def _real(eng, monkeypatch, choice, tag=M.T_N1):
    calls = {"open": [], "put": []}
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda *a: True)
    monkeypatch.setattr(main, "_switch_allows_entries", lambda c: True)
    monkeypatch.setattr(main, "_win_rate_lot_block", lambda c, t: "")
    monkeypatch.setattr(main, "_option_ltp", lambda c: 25000.0)
    import nse_fo_chain
    monkeypatch.setattr(nse_fo_chain, "select_nse_future", lambda u: ({"underlying": u, "kotak_trading_symbol": u + "FUT", "instrument_token": "1",
                                                                       "exchange_segment": "nse_fo", "lot_size": 65, "expiry": "2027-01-26", "dte": 27}, None))
    monkeypatch.setattr(D, "decide", lambda m, c, kind, con, side, px, stop, stats: calls.update(stats=stats, stop=stop, side=side) or {"choice": choice, "why": "loss at the stop Rs7,500 is over 1%"})
    monkeypatch.setattr(D, "open_leg", lambda m, c, **k: calls["open"].append(k) or "placed")
    monkeypatch.setattr(main, "_maybe_place_real_fo_option_entry", lambda *a, **k: calls["put"].append((a[1:], k)))
    with closing(main.get_db()) as c:
        calls["got"] = M.real_open(main, c, tag, M.INDEX[tag], dt.datetime(2026, 12, 30, 10, 17))
    return calls


def test_real_future_when_the_limits_hold(eng, monkeypatch):
    c = _real(eng, monkeypatch, "future")
    k = c["open"][0]
    assert c["got"] == "placed" and k["side"] == "S" and k["src"] == "mday" and k["src_key"] == M.T_N1 and k["stop"] == pytest.approx(25112.5) and c["put"] == []
    assert c["stats"]["pfnet"] > 1 and c["stats"]["viable"] is True


def test_put_stands_in_for_a_refused_short_and_nothing_for_a_refused_long(eng, monkeypatch):
    c = _real(eng, monkeypatch, "shares")
    a, k = c["put"][0]
    assert c["open"] == [] and c["got"] == "put_asked" and a[0] == "^NSEI" and a[2:] == (M.T_N1, "put") and k["index_stop"] == pytest.approx(98.5 * 1.0045)
    assert k["tag_col"].startswith(main.IDX_IP_REAL_PREFIX) and any(x[2] == "skipped_future_limits" for x in eng["logs"])
    c = _real(eng, monkeypatch, "shares", M.T_HHN)
    assert c["open"] == [] and c["put"] == [] and c["got"] == "skipped_future_limits"


def test_nothing_real_when_the_gate_or_the_switch_is_closed(eng, monkeypatch):
    eng["viable"] = False
    assert _real(eng, monkeypatch, "future")["open"] == []
    monkeypatch.undo()


def test_real_leg_leaves_with_its_rule(eng):
    now = lambda *a: type("m", (), {"ist_now": staticmethod(lambda: dt.datetime(*a)), "_nse_regular_trading_day": staticmethod(main._nse_regular_trading_day)})  # noqa: E731
    r = {"strategy_tag": M.T_N1, "day": TODAY, "expiry": "2027-01-26", "src": "mday", "state": "open", "kind": "future", "underlying": "NIFTY"}
    assert M.must_close(now(2026, 12, 30, 14, 0), r) is None and M.must_close(now(2026, 12, 30, 15, 15), r) and M.must_close(now(2026, 12, 31, 9, 16), r)
    h = dict(r, strategy_tag=M.T_HHN)
    assert M.must_close(now(2026, 12, 31, 15, 21), h) is None and M.must_close(now(2027, 1, 1, 15, 21), h) == "held 3 sessions"
    assert D._must_close(now(2026, 12, 31, 9, 16), r).startswith("same-day rule")


def test_paper_close_takes_the_real_leg_along(eng, monkeypatch):
    got = []
    monkeypatch.setattr(D, "close_for", lambda m, c, src, key, why: got.append((src, key)))
    monkeypatch.setattr(M, "real_open", lambda *a: None)
    step(eng, 617)
    eng["fut_px"] = 25200.0
    with closing(main.get_db()) as c:
        main._fno_fut_step(c, now=dt.datetime(2026, 12, 30, 11, 0), allow_open=False)
        row = dict(c.execute("SELECT * FROM fno_fut_paper_trades").fetchone())
    assert row["status"] == "closed" and row["close_reason"] == "stop_0.45pct" and got == [("mday", M.T_N1)]


def test_daily_candles_must_be_there(monkeypatch):
    days = [str(d.date()) for d in pd.bdate_range(end=PREV, periods=30)]
    fr = pd.DataFrame({"Date": days, "Open": 100.0, "High": 101.0, "Low": 99.0, "Close": 100.0})
    m = type("m", (), {"fetch_ohlc": staticmethod(lambda s, p, i: fr)})
    assert LOAD_DAILY(m, TODAY, PREV) == {"events": set(), "close": 100.0, "high": 101.0}
    with pytest.raises(ValueError):
        LOAD_DAILY(m, TODAY, "2026-12-30")


def test_every_tag_is_known_to_its_engine_and_the_registry():
    res = json.load(open("docs/backtest_data/market_day_replay_20261230.json"))["results"]
    d = {x.name: x for x in sr.REGISTRY}
    for t in M.ALL_TAGS:
        if t in (M.T_I15N, M.T_I15B, M.T_HOLN, M.T_HOLB, *M.K.INDEX):
            continue   # B-2281: tests/test_b2281_indicator15.py; B-2374 / B-2377: tests/test_b2375_books.py
        assert main._STRATEGY_TAG_TO_REGISTRY_NAME[t] == t and t not in main.REPLAY_OWED_TAGS and res[t]["pfnet_traded"] > 1
        assert d[t].metrics.pfnet == res[t]["pfnet_traded" if t in M.INDEX else "pfnet"]
    assert M.LONG_TAGS <= main.CHAN_INTRADAY_LONG_TAGS and M.SHORT_TAGS <= main.CHAN_INTRADAY_SHORT_TAGS
    assert {v["tag"] for v in M.VARIANTS} == set(M.INDEX) and "m._mkd.LONG_TAGS" in open(paper_hold.__file__).read()
    assert all(main._swing_strategy_stop_level(t, 92.0, 3.0, 140.0) == 92.0 for t in M.SWINGS)
    for t, r in M.INDEX.items():
        if r.get("put"):
            assert main._option_pool_allows(t, "put")
