"""B-2281 (user 2026-12-31): the 15-minute Buy / Sell indicator: rules, shares short engine, index through View 8, paper table for the rest."""
import datetime as dt
import json
import time
from contextlib import closing

import numpy as np
import pandas as pd
import pytest

import indicator15 as I
import main
import market_day as M
import paper_hold
import strategy_registry as sr

TODAY = "2026-12-31"
SYMS = [f"S{i:03d}.NS" for i in range(120)]
IST = "Asia/Kolkata"
T0 = pd.Timestamp(TODAY, tz=IST)


def candles(kind, last="11:15", today=TODAY, open_min="09:15"):
    """Seven sessions of 15-minute candles, today's up to the one that starts at `last`. weak = falls steadily today on little volume."""
    days = [d for d in pd.date_range(end=today, periods=9, freq="B")]
    t = pd.DatetimeIndex([x for d in days for x in pd.date_range(f"{d:%Y-%m-%d} {open_min}", f"{d:%Y-%m-%d} 15:15", freq="15min")])
    t = t[t <= pd.Timestamp(f"{today} {last}")]
    now, n = t.normalize() == pd.Timestamp(today), len(t)
    c = 100 + 0.1 * np.sin(np.arange(n))
    v = np.full(n, 1000.0)
    k = np.cumsum(now)
    if kind == "weak":
        c, v = np.where(now, 100 - 0.2 * k, c), np.where(now, 500.0, v)
    elif kind == "strong":
        c, v = np.where(now, 100 + 0.2 * k, c), np.where(now, 500.0, v)
    elif kind == "dip":       # flat, then one candle far under its band
        c[-1], v[-1] = 98.5, 500.0
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"Date": t.tz_localize(IST), "Open": o, "High": np.maximum(o, c) + .05, "Low": np.minimum(o, c) - .05, "Close": c, "Volume": v})


# ------------------------------------------------------------------------------------------------------------------- rules
def test_sell_needs_every_vote_and_the_market():
    r = I.series(candles("weak")).iloc[-1]
    assert r["votes"] == -4 and r["quiet"] and r["atr"] > 0 and r["min"] == 675
    assert I.sell(r, -0.001, 0.31) and not I.sell(r, 0.001, 0.5) and not I.sell(r, -0.01, 0.3)
    loud = candles("weak")
    loud.loc[loud.index[-1], "Volume"] = 5000
    assert not I.sell(I.series(loud).iloc[-1], -0.01, 0.9)
    assert not I.sell(I.series(candles("strong")).iloc[-1], -0.01, 0.9)
    assert not I.sell(I.series(candles("weak", "10:45")).iloc[-1], -0.01, 0.9) and I.sell(I.series(candles("weak", "12:45")).iloc[-1], -0.01, 0.9)
    assert not I.sell(I.series(candles("weak", "13:00")).iloc[-1], -0.01, 0.9)


def test_buy_is_the_low_band_after_one():
    assert I.buy(I.series(candles("dip", "13:15")).iloc[-1]) and not I.buy(I.series(candles("dip", "12:30")).iloc[-1])
    assert not I.buy(I.series(candles("flat", "13:15")).iloc[-1]) and not I.buy(I.series(candles("dip", "14:30")).iloc[-1])


def test_no_candle_of_the_future_is_used():
    d = candles("weak", "12:45")
    full, cut = I.series(d), I.series(d.iloc[:-5])
    pd.testing.assert_frame_equal(full.iloc[:-5], cut)


def test_stops_and_windows():
    assert I.stop_price(I.T_SELL, 100, .5) == 101 and I.stop_price(I.T_SELL, 100, 5) == 105 and I.stop_price(I.T_BUY, 100, .5) == 99
    assert I.stop_price(I.T_MCX, 100, .5) == 102
    assert I.too_late(I.T_SELL, 674) and not I.too_late(I.T_SELL, 675) and not I.too_late(I.T_SELL, 805) and I.too_late(I.T_SELL, 806) and not I.too_late("x", 900)
    s, at = I.series(candles("weak", "11:15")), lambda h, m: I.last_candle(I.series(candles("weak", "11:15")), dt.datetime(2026, 12, 31, h, m))  # noqa: E731
    assert at(11, 29) is None          # still forming, and the one before is 14 minutes old
    assert at(11, 30)["min"] == 675 and at(11, 40)["min"] == 675 and at(11, 41) is None and len(s)


# ------------------------------------------------------------------------------------------------------------------ engines
@pytest.fixture
def eng(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    st = {"viable": True, "frames": {}, "ltp": {s: 99.0 if i < 100 else 101.0 for i, s in enumerate(SYMS)}, "nifty": 99.0, "hm": (11, 32), "remarks": [], "fetched": []}
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 31, *st["hm"]))
    monkeypatch.setattr(main, "ist_midnight_epoch", lambda n: 0.0)
    monkeypatch.setattr(main, "_is_strategy_viable_for_real_money", lambda t, **k: st["viable"])
    monkeypatch.setattr(main, "_liquidity_gate", lambda df: (True, ""))
    monkeypatch.setattr(main, "_likely_lower_circuit_locked", lambda df, d: False)
    monkeypatch.setattr(main, "_breadth_symbols", lambda: list(SYMS))
    monkeypatch.setattr(main, "_remark", lambda *a, **k: st["remarks"].append(a))

    def fetch(s, period, tf):
        st["fetched"].append((s, tf))
        return st["frames"].get(s, candles("weak"))
    monkeypatch.setattr(main, "fetch_ohlc", fetch)
    import kotak_live_feed
    ticks = lambda: {**{s: {"ltp": p, "updated_at_utc": time.time()} for s, p in st["ltp"].items()}, "^NSEI": {"ltp": st["nifty"], "updated_at_utc": time.time()}}  # noqa: E731
    monkeypatch.setattr(kotak_live_feed, "get_live_ticks", ticks)
    monkeypatch.setattr(kotak_live_feed, "get_live_tick", lambda s: ticks().get(s))
    I.STATE.clear()
    I._roll(TODAY)
    I.STATE["opens"] = {s: 100.0 for s in SYMS}
    yield st
    I.STATE.clear()
    I.STATE["day"] = None


def scan(symbol="S000.NS"):
    with closing(main.get_db()) as c:
        r = main._indicator15_try_entry(c, symbol, candles("weak"), 99.0, TODAY, "5m", 90_000.0, 1.0, 1.0, "INR", {})
        return r, [dict(x) for x in c.execute("SELECT * FROM signal_state_short")], [dict(x) for x in c.execute(f"SELECT * FROM {I.TABLE}")]


def test_sell_opens_the_short_with_stop_and_target(eng):
    r, pos, paper = scan()
    p = pos[0]
    assert r["action_taken"] == "entered_short" and p["strategy"] == I.T_SELL and p["entry_price"] == 99.0 and not paper
    d = p["stop_loss"] - 99.0
    assert 0 < d <= 4.95 and p["target"] == pytest.approx(99.0 - d, abs=1e-3) and p["qty"] * d <= 450
    m = lambda px, mins: main._chan_short_manage(None, "S000.NS", p, None, None, "5m", mins, px, False)  # noqa: E731
    assert m(99, 720) is None and m(p["stop_loss"], 720) == "stop_hit" and m(p["target"], 720) == "target_hit" and m(99, 890) == "flatten_1515"
    assert I.STATE["signals"]["S000.NS"]["side"] == "SELL"


@pytest.mark.parametrize("why", ["nifty_up", "market_up", "few_prices", "no_open", "early", "late", "gate", "stock_up", "etf"])
def test_no_sell(eng, why, monkeypatch):
    if why == "nifty_up":
        eng["nifty"] = 101.0
    elif why == "market_up":
        eng["ltp"] = {s: 99.0 if i < 77 else 101.0 for i, s in enumerate(SYMS)}   # 64% down
        eng["ltp"]["S000.NS"] = 99.0
    elif why == "few_prices":
        eng["ltp"] = dict(list(eng["ltp"].items())[:90])
    elif why == "no_open":
        I.STATE["opens"] = {}
    elif why in ("early", "late"):
        eng["hm"] = (11, 14) if why == "early" else (13, 11)
    elif why == "gate":
        eng["viable"] = False
    elif why == "stock_up":
        eng["frames"]["S000.NS"] = candles("strong")
    r, pos, _ = scan("NIFTYBEES.NS" if why == "etf" else "S000.NS")
    assert r is None and not pos
    if why in ("nifty_up", "market_up", "early"):
        assert not [f for f in eng["fetched"] if f[0].endswith(".NS")]     # no candles are fetched when the market already says no


def test_buy_is_paper_only_and_closes_itself(eng):
    eng["hm"] = (13, 32)
    eng["frames"]["S005.NS"] = candles("dip", "13:15")
    eng["ltp"]["S005.NS"] = 98.5
    r, pos, paper = scan("S005.NS")
    assert r is None and not pos and paper[0]["tag"] == I.T_BUY and paper[0]["stop_px"] < 98.5 < paper[0]["target_px"]
    assert len(scan("S005.NS")[2]) == 1
    with closing(main.get_db()) as c:
        eng["ltp"]["S005.NS"] = paper[0]["target_px"] + .01
        assert I.step(main, c, dt.datetime(2026, 12, 31, 14, 0)) == 1
        x = I.report(c)["rules"][I.T_BUY]
    assert x["trades"] == x["wins"] == 1 and x["rows"][0]["close_reason"] == "target" and x["paper_only"]


def test_commodity_sell_is_paper_once_a_day_and_out_at_23(eng):
    eng["ltp"]["GC=F"], eng["frames"]["GC=F"] = 150000.0, candles("weak", open_min="09:00")
    with closing(main.get_db()) as c:
        for _ in range(2):
            I.step(main, c, dt.datetime(2026, 12, 31, 11, 32))
        rows = [dict(r) for r in c.execute(f"SELECT * FROM {I.TABLE}")]
        assert [r["symbol"] for r in rows] == ["GC=F"] and rows[0]["stop_px"] > 150000 and rows[0]["target_px"] is None
        assert I.step(main, c, dt.datetime(2026, 12, 31, 22, 59)) == 0 and I.step(main, c, dt.datetime(2026, 12, 31, 23, 0)) == 1


def test_a_missed_day_is_closed_and_left_out_of_the_record(eng):
    with closing(main.get_db()) as c:
        I._paper_open(main, c, I.T_BUY, "S001.NS", .005, "2026-12-30", time.time())
        assert I.step(main, c, dt.datetime(2026, 12, 31, 9, 20)) in (0, 1)
        eng["ltp"].pop("S001.NS")
        assert I.report(c)["rules"][I.T_BUY]["trades"] == 0


def test_index_sell_goes_through_view8_once(eng, monkeypatch):
    asked = []
    monkeypatch.setattr(main, "_fno_fut_legs", lambda: {u: {"future": {"token": u, "lot_size": 65, "expiry": "2027-01-26", "kotak_trading_symbol": u + "F"}} for u in ("NIFTY", "BANKNIFTY")})
    monkeypatch.setattr(main, "_fno_fut_price", lambda *a: 25000.0)
    monkeypatch.setattr(M, "real_open", lambda m, c, tag, r, now: asked.append(tag))
    monkeypatch.setattr(M, "judge", lambda *a, **k: {})
    monkeypatch.setattr(M, "daily", lambda *a: None)
    eng["frames"]["^NSEBANK"] = candles("strong")
    M.STATE.clear()
    M.STATE["day"] = None
    with closing(main.get_db()) as c:
        assert M.enter(main, c, dt.datetime(2026, 12, 31, 11, 5)) == 0
        assert M.enter(main, c, dt.datetime(2026, 12, 31, 11, 32)) == 1 and asked == [M.T_I15N]
        M.STATE["done"].clear()
        assert M.enter(main, c, dt.datetime(2026, 12, 31, 11, 33)) == 0        # a restart does not open it twice
        r = dict(c.execute(f"SELECT * FROM {main._FNO_FUT_TABLE}").fetchone())
    assert json.loads(r["state"])["stop"] == pytest.approx(25112.5) and M.exit_reason(main, r, 25113, dt.datetime(2026, 12, 31, 12, 0)) == "stop_0.45pct"
    assert M.exit_reason(main, r, 24900, dt.datetime(2026, 12, 31, 15, 15)) == "same_day_1515"
    M.STATE.clear()
    M.STATE["day"] = None


def test_the_open_is_the_first_candle_of_today():
    I._roll("x")
    I.note_open(TODAY, "A.NS", candles("weak"))
    assert I.STATE["opens"]["A.NS"] == pytest.approx(candles("weak").pipe(lambda d: d[d.Date >= T0])["Open"].iloc[0])
    I.note_open(TODAY, "B.NS", candles("weak").pipe(lambda d: d[(d.Date < T0) | (d.Date > T0 + pd.Timedelta(hours=10))]))
    assert "B.NS" not in I.STATE["opens"]


def test_registry_gate_and_engine_lists():
    res = json.load(open("docs/backtest_data/indicator15_replay_20261231.json"))["results"]
    d = {x.name: x for x in sr.REGISTRY}
    crit = {"pf_min": 1.23, "pf_max": 100.0, "min_trades": 30, "max_hold_hrs": 144.0}
    for t, k, ok in ((I.T_SELL, I.T_SELL, True), (M.T_I15N, "index", True), (M.T_I15B, "index", True), (I.T_BUY, I.T_BUY, False)):
        assert sr.viability_pfnet(d[t]) == res[k]["pfnet_traded"] and main._STRATEGY_TAG_TO_REGISTRY_NAME[t] == t and t not in main.REPLAY_OWED_TAGS
        assert (main._slot_fail_factors(crit, d[t].metrics, sr.viability_pfnet(d[t])) == []) is ok
    assert d[I.T_BUY].metrics.pfnet < 1 < d[I.T_SELL].metrics.pfnet
    assert I.SHORT_TAGS <= main.CHAN_INTRADAY_SHORT_TAGS and "m._i15.SHORT_TAGS" in open(paper_hold.__file__).read()
    assert I.TABLE in main._GENERIC_MIRROR_UPSTASH_TABLES and all(main._option_pool_allows(t, "put") for t in (M.T_I15N, M.T_I15B))


# ------------------------------------------------------------------------------------------------------- B-2295: index prices
def test_index_values_reach_the_live_prices(monkeypatch):
    import asyncio
    import kotak_live_feed as feed
    from neo_api_client.websocket.feed import SFeedIndex, WsToken
    asked = []

    class WS:
        async def subscribe_index(self, t):
            asked.extend(t)

        def __aiter__(self):
            self.left = [SFeedIndex.model_construct(exchange_segment="nse_cm", instrument_token="26000", name="Nifty 50 ", last_traded_price=25123.4),
                         SFeedIndex.model_construct(exchange_segment="nse_cm", instrument_token="26009", name="Nifty Bank", last_traded_price=0.0),
                         SFeedIndex.model_construct(exchange_segment="nse_cm", instrument_token="1", name="Nifty IT", last_traded_price=5.0)]
            return self

        async def __anext__(self):
            if not self.left:
                raise StopAsyncIteration
            return self.left.pop(0)
    monkeypatch.setattr(feed, "_live_ticks", {})
    monkeypatch.setattr(feed, "on_trade_advance", lambda seg: pytest.fail("an index value is no trade"))
    look = {}

    async def go():
        ws = WS()
        await feed.subscribe_indices(ws, {"^NSEI": ("nse_cm", "Nifty 50"), "^NSEBANK": ("nse_cm", "Nifty Bank"), "A.NS": ("nse_cm", "7")}, look)
        await feed._stream(ws, look)
    asyncio.run(go())
    assert asked == [WsToken("nse_cm", "Nifty 50"), WsToken("nse_cm", "Nifty Bank")]
    assert list(feed._live_ticks) == ["^NSEI"] and feed._live_ticks["^NSEI"]["ltp"] == 25123.4
    assert feed.feed_check(True)["index_no_price"] == ["^NSEBANK"] and feed.market_live_evidence("nse")["count"] == 0


def test_a_refused_index_subscription_leaves_the_shares_alone(monkeypatch):
    import asyncio
    import kotak_live_feed as feed

    class WS:
        async def subscribe_index(self, t):
            raise RuntimeError("no")
    asyncio.run(feed.subscribe_indices(WS(), {"^NSEI": ("nse_cm", "Nifty 50")}, {}))
    assert "RuntimeError" in feed._feed_status["index_error"]
    feed._feed_status["index_error"] = None


def test_index_price_falls_back_to_a_fresh_candle_only(eng):
    now = time.time()
    bars = lambda age: pd.DataFrame({"Date": pd.to_datetime([now - age], unit="s", utc=True), "Close": [25000.0]})  # noqa: E731
    eng["frames"]["^NSEI"] = bars(300)
    assert I.index_px(main, {}, "^NSEI", now) == 25000.0 and I.index_px(main, {"^NSEI": {"ltp": 25100, "updated_at_utc": now}}, "^NSEI", now) == 25100
    eng["frames"]["^NSEI"] = bars(700)
    assert I.index_px(main, {}, "^NSEI", now) is None
