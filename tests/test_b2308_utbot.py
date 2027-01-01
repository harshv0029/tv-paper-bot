"""B-2308: UT Bot Alerts and Linear Regression Candles (utbot.py)."""
import datetime as dt
import json
import sqlite3
import types

import numpy as np
import pandas as pd
import pytest

import main
import market_day
import strategy_registry as sr
import utbot as B

NOW = dt.datetime(2027, 1, 5, 11, 1)
K15 = next(t for t, r in B.INDEX.items() if r["group"] == "^NSEI" and r["tf"] == "15m" and r["side"] == "long" and r["same_day"])


def frame(closes, end, minutes=15, col_tz=True):
    c = np.array(closes, float)
    t = pd.date_range(end=end, periods=len(c), freq=f"{minutes}min")
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"Date": t.tz_localize("Asia/Kolkata") if col_tz else t, "Open": o, "High": np.maximum(o, c) + .5, "Low": np.minimum(o, c) - .5, "Close": c,
                         "Volume": 1.0})


def ohlc(df):
    return (df[k].to_numpy(float) for k in ("Open", "High", "Low", "Close"))


def test_ut_bot_crosses_and_trails():
    c = np.r_[np.linspace(110, 100, 30), np.linspace(101, 112, 12), np.linspace(108, 95, 10)]
    f = frame(c, "2027-01-05 10:45")
    o, h, l, c = ohlc(f)
    atr, sig, st = B.ut(h, l, c, 1)
    assert set(sig[11:]) == {-1, 0, 1} and st[29] == -1 and st[38] == 1 and st[-1] == -1
    first = int(np.flatnonzero(sig == 1)[0])
    assert first >= 30 and st[first - 1] == -1 and st[first] == 1            # a Buy is the change of state
    tr = [h[i] - l[i] for i in range(1)] + [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, 11)]
    assert atr[9] == pytest.approx(np.mean(tr[:10])) and atr[10] == pytest.approx((atr[9] * 9 + tr[10]) / 10)
    assert B.ut(h[:8], l[:8], c[:8], 1)[1].any() == False  # noqa: E712 - too few candles, no signal


def test_linreg_is_the_end_of_the_fitted_line():
    x = np.random.default_rng(3).normal(100, 2, 40)
    got = B.linreg(x)
    want = [np.polyval(np.polyfit(range(11), x[i - 10:i + 1], 1), 10) for i in range(10, 40)]
    assert np.isnan(got[:10]).all() and got[10:] == pytest.approx(want)


def test_no_look_ahead():
    c = 100 * np.exp(np.cumsum(np.random.default_rng(5).normal(0, .01, 300)))
    o, h, l, c = ohlc(frame(c, "2027-01-05 10:45"))
    for r in (B.RULES[t] for t in list(B.RULES)[::9]):
        full = B.marks(o, h, l, c, r)
        cut = B.marks(o[:200], h[:200], l[:200], c[:200], r)
        assert (full[0][:200] == cut[0]).all() and (full[1][:200] == cut[1]).all()


def test_levels_and_trail_never_loosen():
    r = {"side": "long", "stop_atr": 2.0, "same_day": True, "rule": "2r"}
    assert B.levels(r, 100, 1) == (2.0, 98.0, 104.0) and B.levels(r, 100, 9)[0] == 5.0            # at most 5% on a same-day trade
    assert B.levels({**r, "side": "short", "rule": "1.5r"}, 100, 1) == (2.0, 102.0, 97.0)
    assert B.levels({**r, "rule": "be1r"}, 100, 1)[2] is None and B.levels({**r, "rule": "open"}, 100, 1)[2] is None
    be, tr = {**r, "rule": "be1r"}, {**r, "rule": "trail"}
    assert B.trail(be, 100, 2, 98, 101.9) == 98 and B.trail(be, 100, 2, 98, 102) == 100
    assert B.trail(tr, 100, 2, 98, 105) == 103 and B.trail(tr, 100, 2, 103, 101) == 103
    assert B.trail({**tr, "side": "short"}, 100, 2, 102, 95) == 97 and B.trail({**tr, "side": "short"}, 100, 2, 97, 99) == 97
    for rule in B.RULES.values():
        k, stop, _ = B.levels(rule, 100, 1)
        assert k > 0 and (stop < 100 if rule["side"] == "long" else stop > 100)                   # no rule without a stop


def test_only_finished_candles_and_windows():
    f = frame(range(100, 160), "2027-01-05 11:00")
    d = B.finished(f, "15m", NOW)
    assert str(d.index[-1]) == "2027-01-05 10:45:00" and (d.index.hour * 60 + d.index.minute >= 555).all()
    r = {"tf": "15m", "group": "^NSEI", "same_day": True, "side": "long"}
    assert B.in_window(r, "2027-01-05 10:45", NOW) and not B.in_window(r, "2027-01-05 10:45", NOW.replace(minute=12))
    y = NOW.replace(hour=9, minute=20)
    assert not B.in_window(r, "2027-01-04 15:15", y) and B.in_window({**r, "same_day": False}, "2027-01-04 15:15", y)
    assert B.in_window({**r, "tf": "1d", "same_day": False}, "2027-01-04", y) and not B.in_window({**r, "tf": "1d", "same_day": False}, "2027-01-04", NOW)
    daily = pd.DataFrame({"Date": pd.bdate_range(end="2027-01-05", periods=50), "Open": 1.0, "High": 1.1, "Low": .9, "Close": 1.0})
    assert str(B.finished(daily, "1d", NOW).index[-1].date()) == "2027-01-04"                       # today's candle is still forming
    h = frame(range(100, 170), "2027-01-05 10:15", 60)
    four = B.finished(h, "4h", NOW)
    assert str(four.index[-1]) == "2027-01-04 13:15:00" and set(four.index.hour) == {9, 13}


@pytest.fixture
def eng(monkeypatch):
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute(B.DDL)
    with main.closing(main.get_db()) as g:
        ddl = g.execute("SELECT sql FROM sqlite_master WHERE name = ?", (main._FNO_FUT_TABLE,)).fetchone()[0]
        c.execute(ddl)
    B.STATE["bars"].clear()
    B.STATE["uni"] = None
    monkeypatch.setattr(main, "_remark", lambda *a, **k: None)
    monkeypatch.setattr(main, "_remark_error", lambda tag, eng_, what, e, sym=None: (_ for _ in ()).throw(e))
    monkeypatch.setattr(main, "_fno_fut_legs", lambda: {u: {"future": {"token": u, "lot_size": 75, "expiry": "2027-01-28", "kotak_trading_symbol": u + "FUT"}} for u in B.U.values()})
    yield c
    B.STATE["bars"].clear()
    B.STATE["uni"] = None


def only(monkeypatch, tag, x):
    monkeypatch.setattr(B, "INDEX", {tag: B.RULES[tag]})
    monkeypatch.setattr(B, "_bars", lambda *a: "d")
    monkeypatch.setattr(B, "read", lambda r, d: dict(x))


def test_index_paper_real_exit(eng, monkeypatch):
    x = {"bar": "2027-01-05 10:45", "enter": True, "leave": False, "atr": 10.0, "close": 25000.0}
    only(monkeypatch, K15, x)
    monkeypatch.setattr(main, "_fno_fut_price", lambda *a: 25000.0)
    real, shut = [], []
    monkeypatch.setattr(market_day, "real_open", lambda m, c, tag, r, now, src=None: real.append((tag, r, src)))
    monkeypatch.setattr(market_day, "closed", lambda m, c, row, why, src=None, label=None: shut.append((why, src)))
    assert B.enter(main, eng, NOW, 1.0) == 1 and B.enter(main, eng, NOW, 2.0) == 0                  # one trade a candle
    row = eng.execute(f"SELECT * FROM {main._FNO_FUT_TABLE}").fetchone()
    risk = B.levels(B.RULES[K15], 25000.0, 10.0)[0]
    assert row["src_engine"] == "utbot" and json.loads(row["state"])["stop"] == pytest.approx(25000 - risk)
    assert real[0][0] == K15 and real[0][2] == "utbot" and real[0][1]["stop"] == pytest.approx(100 * risk / 25000) and real[0][1]["u"] == "NIFTY"
    assert B.exit_reason(main, eng, row, 25000 - risk - .1, NOW) == "stop" and B.exit_reason(main, eng, row, 25000.0, NOW) is None
    assert B.exit_reason(main, eng, row, 25000.0, NOW.replace(hour=15, minute=15)) == "same_day_out"
    x.update(bar="2027-01-05 11:00", leave=True, enter=False)
    monkeypatch.setattr(B, "read", lambda r, d: dict(x))
    assert B.exit_reason(main, eng, row, 25000.0, NOW.replace(minute=16)) == "opposite_signal"
    B.closed(main, eng, row, "stop")
    assert shut == [("stop", "utbot")]
    eng.execute(f"UPDATE {main._FNO_FUT_TABLE} SET state = '{{}}'")
    assert B.exit_reason(main, eng, eng.execute(f"SELECT * FROM {main._FNO_FUT_TABLE}").fetchone(), 25000.0, NOW) == "state_lost_close"


def test_index_no_price_no_trade(eng, monkeypatch):
    only(monkeypatch, K15, {"bar": "2027-01-05 10:45", "enter": True, "leave": False, "atr": 10.0, "close": 25000.0})
    monkeypatch.setattr(main, "_fno_fut_price", lambda *a: None)
    assert B.enter(main, eng, NOW, 1.0) == 0 and main._FNO_FUT_SKIPS[-1]["reason"] == "skipped_index_future_not_in_feed"
    assert B.enter(main, eng, NOW.replace(hour=15, minute=20), 1.0) == 0


def test_real_twin_uses_every_limit(monkeypatch):
    seen = {}
    import fo_directional as D
    import nse_fo_chain
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "_switch_allows_entries", lambda c: True)
    monkeypatch.setattr(main, "_viability_verdict", lambda t, **k: (True, "viable"))
    monkeypatch.setattr(main, "_win_rate_lot_block", lambda c, t: None)
    monkeypatch.setattr(nse_fo_chain, "select_nse_future", lambda u: ({"kotak_trading_symbol": "X"}, None))
    monkeypatch.setattr(main, "_option_ltp", lambda c: 25000.0)
    monkeypatch.setattr(D, "decide", lambda m, c, kind, ct, side, px, stop, st: seen.update(stop=stop, st=st) or {"choice": "future", "why": "fits"})
    monkeypatch.setattr(D, "open_leg", lambda m, c, **k: seen.update(k) or "opened")
    assert market_day.real_open(main, None, K15, B._rr(K15, 0.4), NOW, src=B.SRC) == "opened"
    assert seen["src"] == "utbot" and seen["tag"] == K15 and seen["stop"] == pytest.approx(25000 * .996) and "B-2308" in seen["reason"] and "UT Bot" in seen["reason"]
    r = {"src": "utbot", "strategy_tag": K15, "day": "2027-01-04", "expiry": "2027-01-28", "state": "open"}
    monkeypatch.setattr(main, "ist_now", lambda: NOW)
    assert "same-day" in D._must_close(main, r) and D._must_close(main, {**r, "day": "2027-01-05"}) is None
    assert "no longer" in D._must_close(main, {**r, "strategy_tag": "gone"})


def test_paper_table_commodity(eng, monkeypatch):
    tag = next(t for t, r in B.PAPER.items() if r["group"] == "commodity" and r["tf"] == "15m" and not r["same_day"])
    r, g = B.RULES[tag], 1 if B.RULES[tag]["side"] == "long" else -1
    px, x = [500.0], {"bar": "2027-01-05 10:45", "enter": True, "leave": False, "atr": 1.0, "close": 50.0}
    monkeypatch.setattr(B, "_tick", lambda *a: px[0])
    monkeypatch.setattr(B, "read", lambda r_, d: dict(x))
    assert B.paper_one(main, eng, tag, "GC=F", "d", NOW, 1.0, False) == 1 and B.paper_one(main, eng, tag, "GC=F", "d", NOW, 1.0, False) == 0
    p = eng.execute(f"SELECT * FROM {B.TABLE}").fetchone()
    assert p["stop_px"] == pytest.approx(500 - g * r["stop_atr"] * 10)                             # the ATR of the world price, scaled to the MCX price
    px[0] = p["stop_px"]
    assert B.paper_one(main, eng, tag, "GC=F", "d", NOW, 2.0, False) == 1
    p = eng.execute(f"SELECT * FROM {B.TABLE}").fetchone()
    assert p["close_reason"] == "stop" and p["net_pct"] == pytest.approx(-r["stop_atr"] * 2 - .08, abs=1e-3)
    assert B.report(eng)["rules"][tag]["trades"] == 1


def test_shares_hourly_paper(eng, monkeypatch):
    calls = []
    monkeypatch.setattr(main, "_breadth_symbols", lambda: ["AAA.NS"])
    monkeypatch.setattr(B, "paper_one", lambda m, c, tag, sym, d, now, ts, nse: calls.append((tag, sym)) or 0)
    f = frame(range(100, 400), "2027-01-05 09:15", 60, col_tz=False)
    f["Date"] = f["Date"].dt.strftime("%Y-%m-%d %H:%M")
    B.step_shares(main, eng, "AAA.NS", f, NOW, 1.0)
    want = {t for t, r in B.PAPER.items() if r["group"] == "shares"}
    assert {t for t, _ in calls} == want and len(want) == 5
    n = len(calls)
    B.step_shares(main, eng, "AAA.NS", f, NOW, 2.0)
    B.step_shares(main, eng, "ZZZ.NS", f, NOW, 2.0)
    assert len(calls) == n                                                                         # the same candle is not read twice; other stocks never


def test_daily_shares_enter_through_the_swing_list(monkeypatch):
    tag = next(iter(B.SWING))
    got = []
    monkeypatch.setattr(main, "_breadth_symbols", lambda: ["AAA.NS", "BBB.NS"])
    monkeypatch.setattr(main, "_nse_equity_market_open_now", lambda: True)
    monkeypatch.setattr(main, "_prev_regular_session", lambda d: "2027-01-04")
    monkeypatch.setattr(B, "finished", lambda df, tf, now: df)
    monkeypatch.setattr(B, "swing_due", lambda d: {tag: {"bar": d, "atr": 2.0}})
    monkeypatch.setattr(main, "_list_swing_enter", lambda c, t, rows, stop, why, day, cap, today: got.append((t, rows, stop(100, 2.0), day)) or len(rows))
    assert main._run_utbot_swing_entries(None, {"AAA.NS": "2027-01-04", "BBB.NS": "2027-01-01"}, 1.0, "2027-01-05") == 1     # an old signal is not bought
    hit = [x for x in got if x[1]]
    assert hit == [(tag, [("AAA.NS", 2.0, "")], 100 - B.RULES[tag]["stop_atr"] * 2.0, "2027-01-04")]


def test_daily_share_exit():
    tag = next(iter(B.SWING))
    up, down = np.linspace(100, 140, 60), np.r_[np.linspace(100, 140, 55), np.linspace(134, 110, 5)]
    mk = lambda c: B.finished(frame(c, "2027-01-04", 1440, col_tz=False), "1d", NOW)  # noqa: E731
    assert B.swing_exit(tag, mk(up), "2026-12-28", 50) is None and B.swing_exit(tag, mk(down), "2026-12-28", 50) == "ut_bot_sell"
    assert B.swing_exit(tag, mk(down), "2027-01-05", 50) is None                                   # a candle before the entry never closes it
    assert B.swing_exit(tag, mk(up), "2026-12-28", 200) == "stop"
    assert main._swing_strategy_stop_level(tag, 92.0, 3.0, 140.0) == 92.0


def test_downloads_a_minute_are_capped(monkeypatch):
    B.STATE["bars"].clear()
    B.STATE["minute"] = None
    asked = []
    m = types.SimpleNamespace(fetch_ohlc=lambda s, p, i: asked.append(s) or frame(range(100, 160), "2027-01-05 10:45"))
    for i in range(9):
        B._bars(m, f"S{i}", "15m", NOW, True)
    assert len(asked) == B.MAX_FETCH
    B._bars(m, "S0", "15m", NOW, True)                                    # already loaded: no second download for the same candle
    B._bars(m, "S8", "15m", NOW.replace(minute=2), True)                  # the rest follow in the next minute
    assert len(asked) == B.MAX_FETCH + 1 and asked[-1] == "S8" and B._bars(m, "S8", "15m", NOW.replace(minute=2), True) is not None
    B.STATE["bars"].clear()


def test_wired_everywhere():
    assert len(B.RULES) == len(B.SWING) + len(B.INDEX) + len(B.PAPER) == 94
    for t, r in B.RULES.items():
        e = main._registry_entry(t)
        assert e is not None and e.metrics.n_trades >= 30 and r["metrics"]["pfnet_traded"] > 1 and main._STRATEGY_TAG_TO_REGISTRY_NAME[t] == t
    assert sr.repriced_pfnet(main._registry_entry(next(iter(B.SWING))).metrics, 0.35) == pytest.approx(B.RULES[next(iter(B.SWING))]["metrics"]["pfnet_traded"], abs=.02)
    assert B.TABLE in main._GENERIC_MIRROR_UPSTASH_TABLES and main._PAPER_ARCHIVE_KEYS[B.TABLE] == ("tag", "symbol", "bar")
    assert "utbot_paper tag,symbol,bar" in open(".github/workflows/table-git-sync.yml").read()
    src = open(B.__file__).read()
    assert "place_order" not in src and types.ModuleType is type(B)
