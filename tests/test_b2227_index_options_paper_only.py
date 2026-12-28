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


def test_commodity_options_are_paper_only_and_nothing_else_is_stopped_there(monkeypatch):
    log = []
    monkeypatch.setattr(main, "_log_real_fo_attempt", lambda c, key, side, status, **k: log.append((key, status)))
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "_log_signal_shadow", lambda *a, **k: None)
    monkeypatch.setattr(main, "_is_strategy_viable_for_real_money", lambda *a, **k: False)
    assert main._COMMODITY_OPTION_UNDERLYINGS == {"GOLDM", "SILVERM", "CRUDEOILM", "NATGASMINI"}
    for sym in main._REAL_OPTION_UNDERLYING:
        for right in ("call", "put"):
            main._maybe_place_real_fo_option_entry(None, sym, 100.0, "t", right)
    got = {k.split(":")[0]: s for k, s in log}
    assert len(log) == 2 * len(main._REAL_OPTION_UNDERLYING)
    assert {u for u, s in got.items() if s == "skipped_commodity_paper_only"} == main._COMMODITY_OPTION_UNDERLYINGS
    assert {s for u, s in got.items() if u not in main._COMMODITY_OPTION_UNDERLYINGS} == {"skipped_strategy_not_viable"}


@pytest.mark.parametrize("row,real", [([1.01, 30], True), ([1.0, 500], False), ([5.0, 29], False), ([None, 40], False), (None, False)])
def test_commodity_rule_needs_its_own_pfnet_above_1_on_30_trades(monkeypatch, row, real):
    monkeypatch.setattr(main, "_COMMODITY_OPTION_ROWS", {"x": [0.5, 99], **({"t": row} if row else {})})
    assert (main._commodity_option_paper_only("t") is None) is real


def test_no_commodity_rule_passes_on_the_28_dec_results_and_a_missing_file_means_paper(monkeypatch):
    monkeypatch.setattr(main, "_COMMODITY_OPTION_ROWS", {})
    assert main._commodity_option_paper_only(None)
    assert len(main._COMMODITY_OPTION_ROWS) > 900
    assert not [t for t in main._COMMODITY_OPTION_ROWS if main._commodity_option_paper_only(t) is None]
    monkeypatch.setattr(main, "_COMMODITY_OPTION_ROWS", {})
    monkeypatch.setattr(main, "COMMODITY_OPTION_PFNET_FILE", "/nonexistent.json")
    assert "unreadable" in main._commodity_option_paper_only("t")
