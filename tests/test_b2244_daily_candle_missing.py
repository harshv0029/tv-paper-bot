"""B-2244: no new daily-candle swing trade while the previous session's daily candle is missing; exits still run."""
import datetime as dt
from contextlib import closing

import numpy as np
import pandas as pd
import pytest

import main

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
TODAY = "2026-12-29"  # Tuesday; Friday 25-Dec was a holiday, so the sessions before are 28-Dec and 24-Dec


def frame(last, n=300, forming=True):
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range(end=last, periods=n)] + ([TODAY] if forming else [])
    return pd.DataFrame({"Date": days, "Open": 100.0, "High": 101.0, "Low": 99.0, "Close": 100.0, "Volume": 1e6})


@pytest.mark.parametrize("last,today,missing", [
    ("2026-12-28", TODAY, False), ("2026-12-24", TODAY, True), (TODAY, TODAY, False),
    ("2026-12-24", "2026-12-28", False),   # the holiday 25-Dec and the weekend are not missing candles
    ("2026-12-23", "2026-12-28", True), ("2026-12-28", "2026-12-28", False)])
def test_the_previous_session_is_asked_from_the_calendar(last, today, missing):
    assert main._daily_candle_missing(frame(last, forming=False), today) is missing


def test_an_unreadable_day_counts_as_missing():
    assert main._daily_candle_missing(pd.DataFrame({"Close": np.ones(3)}), TODAY) is True


@pytest.fixture
def world(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 29, 11, 0, tzinfo=IST))
    monkeypatch.setattr(main, "_nse_equity_market_open_now", lambda *a: True)
    monkeypatch.setattr(main, "SWING_WATCHLIST", ["OLD.NS", "NEW.NS"])
    monkeypatch.setattr(main, "_swing_prefetch_daily",
                        lambda syms: {"OLD.NS": (frame("2026-12-24"), None), "NEW.NS": (frame("2026-12-28"), None)})
    monkeypatch.setattr(main, "_oneil_daily_fetch_index", lambda: None)
    monkeypatch.setattr(main, "is_real_swing_trading_enabled", lambda: False)
    monkeypatch.setattr(main, "_swing_position_size", lambda *a, **k: 5)
    notes = []
    monkeypatch.setattr(main, "_remark", lambda tag, engine, reason, symbol=None, *a, **k: notes.append((engine, reason, symbol)))
    real = []
    monkeypatch.setattr(main, "_maybe_place_real_swing_entry", lambda conn, sym, *a, **k: real.append(sym))
    monkeypatch.setattr(main, "_maybe_place_real_swing_short_entry", lambda conn, sym, *a, **k: real.append(sym))
    for n in ("_run_pattern_cell_entries", "_run_short_swing_1h_pass", "_run_long_swing_1h_pass", "_run_month_effect_short_pass"):
        monkeypatch.setattr(main, n, lambda *a, **k: None)
    yield notes, real
    main._SWING_STALE_DAILY.clear()


def test_long_entries_only_in_the_stock_with_its_candle(world, monkeypatch):
    notes, real = world
    monkeypatch.setattr(main, "power_play_entry_signal", lambda df: {"entry_price": 100.0, "stop_loss": 95.0, "atr_at_entry": 2.0})
    monkeypatch.setattr(main, "_run_sector_rotation_entries", lambda *a: None)
    monkeypatch.setattr(main, "_run_short_swing_pass", lambda *a: None)
    with closing(main.get_db()) as c:
        main._run_swing_scan_pass(c)
        assert [r[0] for r in c.execute("SELECT symbol FROM signal_state_swing")] == ["NEW.NS"]
    assert real == ["NEW.NS"]
    assert ("swing", "skipped_daily_candle_missing", "OLD.NS") in notes
    assert not any(r == "skipped_daily_candle_missing" and s == "NEW.NS" for _e, r, s in notes)


def test_sector_rotation_and_shorts_wait_too(world, monkeypatch):
    notes, real = world
    monkeypatch.setattr(main, "sector_rotation_picks", lambda dfs, **k: ["OLD.NS"])
    tried = []
    monkeypatch.setattr(main, "_short_swing_try_entry", lambda conn, sym, *a: tried.append(sym) or True)
    with closing(main.get_db()) as c:
        main._run_swing_scan_pass(c)
        assert c.execute("SELECT COUNT(*) FROM signal_state_swing").fetchone()[0] == 0
    assert tried == ["NEW.NS"] and real == []
    assert ("swing_short", "skipped_daily_candle_missing", "OLD.NS") in notes


def test_an_open_trade_still_exits_on_the_old_candle(world, monkeypatch):
    monkeypatch.setattr(main, "_run_sector_rotation_entries", lambda *a: None)
    monkeypatch.setattr(main, "_run_short_swing_pass", lambda *a: None)
    monkeypatch.setattr(main, "power_play_exit_reason", lambda *a: ("stop_hit", 100.0))
    out = []
    monkeypatch.setattr(main, "_maybe_place_real_swing_exit", lambda conn, sym, **k: out.append(sym))
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO signal_state_swing (symbol, strategy, entry_day, entry_price, initial_stop_loss, qty, entry_ts, fx_to_inr, "
                  "atr_at_entry, running_max_close) VALUES ('OLD.NS', 'power_play', '2026-12-23', 100, 95, 1, 1, 1, 2, 100)")
        c.commit()
        main._run_swing_scan_pass(c)
        assert c.execute("SELECT COUNT(*) FROM signal_state_swing WHERE symbol = 'OLD.NS'").fetchone()[0] == 0
    assert out == ["OLD.NS"]


def test_the_list_is_rebuilt_on_every_pass(world, monkeypatch):
    main._SWING_STALE_DAILY.add("GONE.NS")
    for n in ("_run_sector_rotation_entries", "_run_short_swing_pass"):
        monkeypatch.setattr(main, n, lambda *a, **k: None)
    with closing(main.get_db()) as c:
        main._run_swing_scan_pass(c)
    assert main._SWING_STALE_DAILY == {"OLD.NS"}
