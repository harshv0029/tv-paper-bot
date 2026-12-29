"""B-2213: daily frames as data_fetch.fetch_ohlc returns them ("Date" column, plain 0..n row index): today's unfinished candle
is recognised, and the 915 daily book cells stay fast with exactly the uncached signals."""
import datetime as dt
import sqlite3
from contextlib import closing

import numpy as np
import pandas as pd
import pytest

import main

TODAY = "2026-09-01"  # Tuesday
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def frame(seed=0, n=400, last="2026-08-31"):
    rng = np.random.default_rng(seed)
    c = 500 * np.exp(np.cumsum(rng.standard_t(3, n) * 0.012))
    o = c * (1 + rng.normal(0, 0.006, n))
    h, l = np.maximum(o, c) * (1 + abs(rng.normal(0, 0.008, n))), np.minimum(o, c) * (1 - abs(rng.normal(0, 0.008, n)))
    v = rng.lognormal(12, 0.8, n)
    d = pd.bdate_range(end=last, periods=n).strftime("%Y-%m-%d")
    return pd.DataFrame({"Date": d, "Open": o, "High": h, "Low": l, "Close": c, "Volume": v})  # RangeIndex


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setattr(main, "_add_nse_trading_days", lambda d, n: TODAY)
    monkeypatch.setattr(main, "_BOOK_DAY_SIGS", {})
    monkeypatch.setitem(main._ONEIL_DAILY_IDX, "close", None)
    monkeypatch.setattr(main, "_BOOK_DAY_TLS", type(main._BOOK_DAY_TLS)())


def index_closes(seed=99, n=400):
    f = frame(seed, n)
    main._oneil_daily_set_index(pd.Series(f["Close"].to_numpy(float), index=list(f["Date"])))


def uncached(df, tag, px):
    cell = main.BOOK_DAILY_CELLS[tag]
    sig, eod, atr = main._book_last_bar(main._book_daily_frame(df), cell, None)
    stop = cell[0].stop_price(px, atr, cell[6], "long") if sig == 1 and not eod else None
    if stop is None or not 0 < stop < px:
        return None
    return {"entry_price": px, "stop_loss": float(stop), "atr_at_entry": atr, "risk": px - float(stop),
            "direction": "long", "signal_day": str(df["Date"].iloc[-1])}


def one_cell_per_signal():
    seen = {}
    for t, c in main.BOOK_DAILY_CELLS.items():
        seen.setdefault(c[:6], t)
    return list(seen.values())


def test_last_day_is_read_from_the_date_column_or_the_index():
    f = frame()
    assert main._bar_day(f) == "2026-08-31"
    assert main._bar_day(f.set_index("Date")) == "2026-08-31"


def test_cached_signals_equal_the_uncached_ones():
    index_closes()
    fired = 0
    for seed in range(60):
        df = frame(seed)
        px = float(df["Close"].iloc[-1])
        for tag in one_cell_per_signal():
            want = uncached(df, tag, px)
            for again in (df, df, df.copy()):  # same pass, same pass, next pass
                assert main.book_daily_entry_signal(again, tag, live_px=px, today=TODAY, symbol=f"S{seed}") == want
            fired += want is not None
    assert fired >= 10


def test_a_new_or_corrected_candle_is_computed_again(monkeypatch):
    calls = []
    real = main._book_last_bar
    monkeypatch.setattr(main, "_book_last_bar", lambda f, c, s=None: calls.append(1) or real(f, c, s))
    tag = next(iter(main.BOOK_DAILY_CELLS))
    df = frame()

    def ask(f, sym="A.NS"):
        main.book_daily_entry_signal(f, tag, live_px=100.0, today=TODAY, symbol=sym)
        return len(calls)
    assert ask(df) == 1 and ask(df.copy()) == 1  # next pass, same finished candles
    fixed = df.copy()
    fixed.loc[399, "Low"] *= 0.9
    assert ask(fixed) == 2 and ask(df.iloc[:-1]) == 3 and ask(df, "B.NS") == 4


def test_index_signals_follow_the_index_closes(monkeypatch):
    calls = []
    real = main._book_last_bar
    monkeypatch.setattr(main, "_book_last_bar", lambda f, c, s=None: calls.append(1) or real(f, c, s))
    fams = {"ltcm_relval", "dp_index_lead", "ein_hype_break", "chan2_hedge_spread_bb"}
    tag = next(t for t, c in main.BOOK_DAILY_CELLS.items() if c[1] in fams)
    df = frame()

    def ask():
        main.book_daily_entry_signal(df, tag, live_px=100.0, today=TODAY, symbol="A.NS")
        return len(calls)
    assert ask() == 1  # index missing: no signal
    index_closes()
    assert ask() == 2  # it arrived: computed again
    s = main._ONEIL_DAILY_IDX["close"]
    main._oneil_daily_set_index(pd.concat([s, pd.Series({TODAY: 1.0})]))
    assert ask() == 2  # today's forming index bar is after the signal day: not read


def test_all_book_cells_share_38_signals_and_memory_stays_bounded(monkeypatch):
    calls = []
    real = main._book_last_bar
    monkeypatch.setattr(main, "_book_last_bar", lambda f, c, s=None: calls.append(1) or real(f, c, s))
    monkeypatch.setattr(main, "_BOOK_DAY_MAX_SYMBOLS", 3)
    df = frame()
    for tag in main.BOOK_DAILY_CELLS:
        main.book_daily_entry_signal(df, tag, live_px=100.0, today=TODAY, symbol="A.NS")
    assert len(calls) == len({c[:6] for c in main.BOOK_DAILY_CELLS.values()}) < 60
    for k in range(9):
        main.book_daily_entry_signal(df, tag, live_px=100.0, today=TODAY, symbol=f"X{k}")
        assert len(main._BOOK_DAY_SIGS) <= 3


def test_oneil_trigger_setups_are_shared_and_unchanged(monkeypatch):
    calls = []
    real = main._b2063_daily_fired
    monkeypatch.setattr(main, "_b2063_daily_fired", lambda *a: calls.append(1) or real(*a))
    df = frame(3)
    op = float(df["Close"].iloc[-1])
    for tag, cell in main.B2063_CELLS.items():
        assert main.b2063_daily_fired(df, cell, "A.NS", op) == real(df, cell, "A.NS", op)
    assert 0 < len(calls) < len(main.B2063_CELLS) / 2


def bars15(days):
    t = [f"{d} {h:02d}:{m:02d}" for d in days for h in range(9, 16) for m in (0, 15, 30, 45) if (9, 15) <= (h, m) <= (15, 15)]
    n = len(t)
    return pd.DataFrame({"Date": t, "Open": 100.0, "High": 101.0, "Low": 99.0, "Close": 100.0, "Volume": 1.0}, index=range(n))


@pytest.mark.parametrize("last,today,entries", [
    ("2026-08-31", "2026-09-01", 1),   # finished candles only: the live case, it never fired before
    ("2026-09-01", "2026-09-01", 1),   # today's candle still in the frame
    ("2026-09-01", "2026-09-02", 0),   # second September session
    ("2026-08-31", "2026-09-02", 0),   # daily candles one day late: no entry on yesterday's signal
    ("2026-07-31", "2026-08-03", 0)])
def test_september_short_fires_on_its_first_session_only(monkeypatch, tmp_path, last, today, entries):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    monkeypatch.setattr(main, "_is_strategy_wired", lambda t: True)
    monkeypatch.setattr(main, "_short_swing_size", lambda *a: 1)
    monkeypatch.setattr(main, "_maybe_place_real_swing_short_entry", lambda *a: None)
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range(end=today, periods=4)]
    with closing(main.get_db()) as c:
        main._run_month_effect_short_pass(c, {"A.NS": frame(last=last)}, 100000.0, today, fetch15=lambda s: bars15(days))
        rows = c.execute("SELECT entry_day, entry_price, initial_stop_loss FROM signal_state_swing_short").fetchall()
    assert len(rows) == entries
    assert all(r[0] == today and r[2] > r[1] for r in rows)


def test_september_short_leaves_at_the_open_of_its_last_day_not_a_day_later(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    tag = next(t for t, (k, h) in main.MONTH_EFFECT_SHORT_CELLS.items() if h == 25)
    closed = []
    monkeypatch.setattr(main, "_short_swing_close_paper", lambda conn, s, pos, px, why: closed.append((s, px, why)))
    df = frame(last="2026-09-01")
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO signal_state_swing_short (symbol, strategy, entry_day, entry_price, initial_stop_loss, qty, entry_ts,"
                  " fx_to_inr, atr_at_entry) VALUES ('A.NS', ?, '2026-09-01', 100, 1e9, 1, 0, 1, 1)", (tag,))
        monkeypatch.setattr(main, "_SWING_LIVE_OHL", {})
        monkeypatch.setattr(main, "_SWING_LIVE_PX", {})
        main._run_month_effect_short_pass(c, {"A.NS": df}, 1e5, "2026-09-02")
        assert closed == []  # no price of today yet
        main._SWING_LIVE_OHL["A.NS"], main._SWING_LIVE_PX["A.NS"] = (97.0, 98.0), 96.0
        main._run_month_effect_short_pass(c, {"A.NS": df}, 1e5, "2026-09-02")
    assert closed == [("A.NS", 97.0, "short_swing_max_hold_timeout")]


def test_todays_unfinished_candle_is_dropped_and_sets_the_live_price(monkeypatch, tmp_path):
    """The swing pass on a real-shaped frame: rules see yesterday's candle, the live price is today's."""
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    now = dt.datetime(2026, 9, 1, 11, 0, tzinfo=IST)
    monkeypatch.setattr(main, "ist_now", lambda: now)
    monkeypatch.setattr(main, "_nse_equity_market_open_now", lambda *a: True)
    monkeypatch.setattr(main, "SWING_WATCHLIST", ["A.NS"])
    df = frame(last=TODAY)
    monkeypatch.setattr(main, "_swing_prefetch_daily", lambda syms: {"A.NS": (df, None)})
    monkeypatch.setattr(main, "_oneil_daily_fetch_index", lambda: None)
    monkeypatch.setattr(main, "is_real_swing_trading_enabled", lambda: False)
    seen = {}

    class Stop(BaseException):
        pass

    def grab(frames):
        seen.update(last=main._SWING_LIVE_PX.copy(), ohl=main._SWING_LIVE_OHL.copy(), n=[len(v) for v in frames.values()])
        raise Stop
    monkeypatch.setattr(main, "_compute_minervini_rs_percentiles", grab)
    with closing(main.get_db()) as c, pytest.raises(Stop):
        main._run_swing_scan_pass(c)
    assert seen["n"] == [len(df) - 1] and seen["last"] == {"A.NS": float(df["Close"].iloc[-1])}
    assert seen["ohl"] == {"A.NS": (float(df["Open"].iloc[-1]), float(df["High"].iloc[-1]))}
