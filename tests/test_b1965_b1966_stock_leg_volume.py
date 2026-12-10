"""B-1965 (user 2026-12-10, approved 1+2+3): stock option legs read a background 30 s band watch, else a 2-minute
triple look (each minute >= 2 lots, fresh quote), and need >= 50 lots in the last 5 minutes. B-1966: shadow volume
identifiers (last-trade age, active minutes, burst share, trade-count proxy, median spread, qty vs 5-min volume, OI
change) are logged on every candidate strike, never a gate."""
import inspect

import main
import nse_fo_chain
from tests.test_b1952_b1955_single_leg_strike_index import _watch_minutes, act_env, chain  # noqa: F401 (fixtures)


def _sleeper(chain, clock, per_min):
    slept = []

    def sleep(s_):
        slept.append(s_)
        clock["t"] += s_
        lots = per_min[len(slept) - 1]
        for k in range(25000, 27001, 50):
            chain["vol"][k] = chain["vol"].get(k, 10_000_000) + 75 * lots
    return slept, sleep


def test_stock_leg_without_watch_takes_the_2_minute_triple_look(act_env, monkeypatch):
    chain, clock, kw = act_env
    slept, sleep = _sleeper(chain, clock, [12, 12])
    monkeypatch.setattr(nse_fo_chain, "_sleep", sleep)
    c, err = nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "call", activity_check="stock", **kw)
    assert slept == [60, 60] and err is None and "tr" in c["liquidity_note"] and "sh[" in c["liquidity_note"]


def test_triple_look_rejects_a_burst_and_a_thin_two_minutes(act_env, monkeypatch):
    chain, clock, kw = act_env
    slept, sleep = _sleeper(chain, clock, [0, 40])  # nothing in minute 1, a burst in minute 2 (the TITAN pattern)
    monkeypatch.setattr(nse_fo_chain, "_sleep", sleep)
    c, err = nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "call", activity_check="stock", **kw)
    assert c is None and "tl0/40lots<2permin" in err and "sh[" in err
    nse_fo_chain._VOL_SAMPLES.clear()
    slept, sleep = _sleeper(chain, clock, [3, 3])
    monkeypatch.setattr(nse_fo_chain, "_sleep", sleep)
    c, err = nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "call", activity_check="stock", **kw)
    assert c is None and "tl6lots<20in2min" in err


def test_stock_leg_with_watch_needs_50_lots_in_5_minutes(act_env, monkeypatch):
    chain, clock, kw = act_env
    slept = []
    monkeypatch.setattr(nse_fo_chain, "_sleep", lambda s_: slept.append(s_))
    _watch_minutes(chain, clock, lambda k, m: 8)  # 8 lots/min passes the index rule (>= 5) but is 40 lots / 5 min
    c, err = nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "call", activity_check="stock", **kw)
    assert slept == [] and c is None and "5m40lots<50" in err
    nse_fo_chain._VOL_SAMPLES.clear()
    _watch_minutes(chain, clock, lambda k, m: 300)
    c, err = nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "call", activity_check="stock", **kw)
    assert slept == [] and err is None and "hi" in c["liquidity_note"]


def test_index_leg_keeps_the_20s_double_look_fallback(act_env, monkeypatch):
    chain, clock, kw = act_env
    slept = []
    monkeypatch.setattr(nse_fo_chain, "_sleep", lambda s_: slept.append(s_))
    nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "call", activity_check="history", **kw)
    assert slept == [20]


def test_shadow_metrics_are_pure():
    now = 60_000_000.0
    nse_fo_chain._OI_FIRST.clear()
    nse_fo_chain.record_vol_sample("T", 1000, 10, now=now - 600, spread=1.0, oi=5000)
    h = [(now - 600 + 60 * i, v, 10.0, sp, 5000 + 10 * i)
         for i, (v, sp) in enumerate([(1000, 1.0), (1000, 2.0), (1000, 3.0), (1000, 2.0), (1150, 2.5),
                                      (1150, 1.5), (1150, 9.0), (1200, 2.0), (1200, 2.0), (1200, 2.0)])]
    m = nse_fo_chain.shadow_metrics(h, now, qty=25, token="T")
    assert m["am"] == "2/9" and m["bs"] == 75 and m["tc"] == 2 and m["lt"] == 180.0
    assert m["ms"] == 2.0 and m["q5"] == 0.5 and m["doi"] == 90
    big = 1_800_000_000.0  # a real epoch (the quote field is read only when it looks like one)
    assert nse_fo_chain.shadow_metrics([(big - 60, 1, 1.0, None, None)], big, quote={"last_trade_time": str(big - 7)})["lt"] == 7.0
    assert nse_fo_chain.shadow_note(nse_fo_chain.shadow_metrics([], now)) == "sh[ltna amna bsna tcna msna q5na doina]"
    nse_fo_chain._OI_FIRST.clear()


def test_stock_watch_ranks_by_turnover_and_caps(monkeypatch):
    monkeypatch.setattr(main, "WATCHLIST", ["AAA.NS", "BBB.NS", "CCC.NS", "ZZZ.NS"])
    monkeypatch.setattr(main, "_swing_option_underlying", lambda s: None if s == "ZZZ.NS" else s[:-3])
    monkeypatch.setattr(nse_fo_chain, "STOCK_WATCH_MAX_STOCKS", 2)
    ticks = {"AAA.NS": {"ltp": 100, "volume_traded_today": 10}, "BBB.NS": {"ltp": 50, "volume_traded_today": 1000},
             "CCC.NS": {"ltp": 10, "volume_traded_today": 500}, "ZZZ.NS": {"ltp": 1e6, "volume_traded_today": 1e6}}
    assert main._stock_watch_underlyings(ticks) == [("BBB", 50.0), ("CCC", 10.0)]


def test_band_watch_thread_samples_and_the_tick_steps_aside(monkeypatch):
    import datetime as dt
    calls = []
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 10, 11, 0))
    monkeypatch.setattr(main, "is_nse_trading_day", lambda d=None: True)
    monkeypatch.setattr(main, "_index_band_spot", {"NIFTY": 26000.0})
    monkeypatch.setattr(main, "_stock_watch_underlyings", lambda: [("TITAN", 3900.0)])
    monkeypatch.setattr(nse_fo_chain, "sample_band", lambda u, s, band=12: calls.append((u, band)) or 1)
    monkeypatch.setattr(main, "_BAND_WATCH", {"running": False, "runs": 0, "last_s": None, "last_error": None, "stocks": 0})
    main._band_watch_loop(sleep=lambda s_: None, rounds=1)
    assert calls == [("NIFTY", 12), ("TITAN", nse_fo_chain.STOCK_WATCH_BAND)] and main._BAND_WATCH["runs"] == 1
    calls.clear()
    main._run_index_band_sampler(None)  # the slow tick no longer samples while the thread runs
    assert calls == []
    src = inspect.getsource(main)
    assert 'target=_band_watch_loop, name="band-watch"' in src
