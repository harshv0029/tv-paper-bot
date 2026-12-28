"""B-2227: index option rules open paper trades only; every other category keeps its own path."""
import datetime as dt

import numpy as np
import pandas as pd
import pytest

import main


@pytest.fixture
def seen(monkeypatch):
    log, buys = [], []
    monkeypatch.setattr(main, "_log_real_fo_attempt", lambda c, key, side, status, **k: log.append((key, status, k.get("detail"))))
    monkeypatch.setattr(main, "_maybe_place_real_fo_option_entry", lambda *a, **k: buys.append(a))
    return log, buys


def test_the_switch_is_off():
    assert main.INDEX_OPTION_REAL is False


@pytest.mark.parametrize("d,key", [("long", "NIFTY:CALL"), ("short", "NIFTY:PUT")])
def test_index_engine_logs_and_never_buys(seen, d, key):
    log, buys = seen
    main._idx_ip_real_open(None, {"tag": "t", "dir": d, "symbol": "^NSEI", "tf": "1d"}, "2026-12-29 09:15", dt.datetime(2026, 12, 29, 9, 20), 100.0, 99.0)
    assert buys == [] and [x[:2] for x in log] == [(key, "skipped_index_paper_only")]


def test_daily_index_scan_logs_and_never_buys(seen, monkeypatch):
    log, buys = seen
    px = np.full(60, 100.0)
    df = pd.DataFrame({"Open": px, "High": px, "Low": px, "Close": px, "Volume": px})
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 29, 10, 0))
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "_nse_closed_day", lambda *a: False)
    monkeypatch.setattr(main, "_index_option_scan_last_ts", 0)
    monkeypatch.setattr(main, "_index_option_entry_day", {})
    monkeypatch.setattr(main, "_INDEX_OPTION_CHAIN_SYMBOLS", {"^NSEI": "NIFTY"})
    monkeypatch.setattr(main, "fetch_ohlc", lambda *a, **k: df)
    monkeypatch.setattr(main, "_is_strategy_viable_for_real_money", lambda *a, **k: True)
    monkeypatch.setattr(main, "_fo_strike_setup_signals", lambda: (("a_rule", lambda d: {"x": 1}),))
    monkeypatch.setattr(main, "_index_option_short_signals", lambda: ())
    main._run_index_swing_option_scan(None)
    assert buys == [] and [x[:2] for x in log] == [("NIFTY:CALL", "skipped_index_paper_only")]
