"""B-2288: a due 1h / 4h exit of a share really held is sent at the start of the swing scan, not after every entry scan (BPCL, 31-Dec-2026)."""
import datetime as dt
from contextlib import closing

import pandas as pd
import pytest

import main
from tests.test_b2244_daily_candle_missing import IST, TODAY, frame

TAG = "macddiv__line_any__long__1h__atr2_w5__nonovl__v2"
H = pd.DataFrame({"Date": pd.date_range("2026-12-01 09:15", periods=80, freq="h").astype(str), "Open": 100.0, "High": 101.0, "Low": 99.0, "Close": 100.0, "Volume": 1e5})


def hold(c, sym, tag=TAG, real=True):
    c.execute("INSERT INTO signal_state_swing (symbol, strategy, entry_day, entry_price, initial_stop_loss, qty, entry_ts, atr_at_entry, running_max_close, gap_low) VALUES (?,?,'2026-12-24',100,95,5,1,2,100,90)", (sym, tag))
    if real:
        c.execute("INSERT INTO real_positions_swing (symbol, kotak_trading_symbol, qty, entry_price, opened_at, day, stop_loss) VALUES (?,?,5,100,1,'2026-12-24',95)", (sym, sym))
    c.commit()


@pytest.fixture
def world(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    log = []
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 29, 9, 40, tzinfo=IST))
    monkeypatch.setattr(main, "_nse_equity_market_open_now", lambda *a: True)
    monkeypatch.setattr(main, "SWING_WATCHLIST", ["AAA.NS", "BPCL.NS"])
    monkeypatch.setattr(main, "_swing_prefetch_daily", lambda s: log.append("prefetch") or {x: (frame("2026-12-28"), None) for x in s})
    monkeypatch.setattr(main, "_oneil_daily_fetch_index", lambda: None)
    monkeypatch.setattr(main, "is_real_swing_trading_enabled", lambda: False)
    monkeypatch.setattr(main, "_swing_position_size", lambda *a, **k: 5)
    monkeypatch.setattr(main, "_sync_signal_state_swing_external", lambda *a, **k: None)
    monkeypatch.setattr(main, "_swing_1h_long_frame", lambda fetch, s: H)
    monkeypatch.setattr(main, "_macddiv_long_1h_exit", lambda df, pos: ("rule_exit", 101.0))
    monkeypatch.setattr(main, "_maybe_place_real_swing_exit", lambda c, s, reason=None: log.append(("sell", s, reason)))
    monkeypatch.setattr(main, "_maybe_place_real_swing_entry", lambda c, s, *a, **k: log.append(("buy", s)))
    for n in ("_run_pattern_cell_entries", "_run_short_swing_1h_pass", "_run_short_swing_pass", "_run_sector_rotation_entries", "_run_breadth_rise_entries"):
        monkeypatch.setattr(main, n, lambda *a, **k: None)
    monkeypatch.setattr(main, "_run_long_swing_1h_pass", lambda *a, **k: log.append("1h pass"))
    with closing(main.get_db()) as c:
        yield c, log


def test_the_sale_goes_out_before_any_entry_work_and_the_share_is_not_bought_back(world, monkeypatch):
    c, log = world
    hold(c, "BPCL.NS")
    monkeypatch.setattr(main, "power_play_entry_signal", lambda df: {"entry_price": 100.0, "stop_loss": 95.0, "atr_at_entry": 2.0})
    main._run_swing_scan_pass(c)
    assert log[0] == ("sell", "BPCL.NS", f"{TAG} paper swing exit: rule_exit") and log.index("prefetch") == 1
    assert ("buy", "AAA.NS") in log and ("buy", "BPCL.NS") not in log and log[-1] == "1h pass"
    assert not c.execute("SELECT 1 FROM signal_state_swing WHERE symbol = 'BPCL.NS'").fetchone()
    assert c.execute("SELECT 1 FROM swing_done_today WHERE symbol = 'BPCL.NS' AND day = ?", (TODAY,)).fetchone()


def test_only_shares_really_held_under_a_1h_or_4h_rule(world):
    c, log = world
    hold(c, "PAPER.NS", real=False)
    hold(c, "DAILY.NS", tag="gap_and_go")
    assert main._run_held_1h_long_exits_first(c) == 0 and not log
    assert c.execute("SELECT COUNT(*) FROM signal_state_swing").fetchone()[0] == 2


def test_no_exit_due_changes_nothing(world, monkeypatch):
    c, log = world
    hold(c, "BPCL.NS")
    monkeypatch.setattr(main, "_macddiv_long_1h_exit", lambda df, pos: None)
    assert main._run_held_1h_long_exits_first(c) == 0 and not log
    assert c.execute("SELECT initial_stop_loss FROM signal_state_swing").fetchone()[0] == 95 and not c.execute("SELECT 1 FROM swing_done_today").fetchone()


@pytest.mark.parametrize("bad", ["fetch", "short", "db"])
def test_a_failure_never_stops_the_other_shares_or_the_scan(world, monkeypatch, bad):
    c, log = world
    hold(c, "AAA.NS")
    hold(c, "BPCL.NS")
    if bad == "db":
        c.execute("ALTER TABLE real_positions_swing RENAME TO gone")
        assert main._run_held_1h_long_exits_first(c) == 0
        return
    monkeypatch.setattr(main, "_swing_1h_long_frame", lambda f, s: H if s == "BPCL.NS" else (H.head(20) if bad == "short" else 1 / 0))
    assert main._run_held_1h_long_exits_first(c) == 1 and [x[1] for x in log] == ["BPCL.NS"]


def test_every_rule_family_uses_its_own_exit(monkeypatch):
    for tags, fn in ((main.ENVELOPE_LONG_LIVE_CELLS, "_envelope_long_1h_exit"), (main.CUP_CHEAT_LONG_LIVE_CELLS, "_cup_cheat_long_1h_exit"), (main.CHAN_KALMAN_1H_CELLS, "_chan_kalman_long_1h_exit"),
                     (main.BRK20_1H_LONG_CELLS, "_brk20_long_1h_exit"), (main.ISLAND_TFS_LONG_4H_TAGS, "_island_long_4h_exit"), (main.PL1D_TFS_LONG_4H_TAGS, "_pl1d_long_4h_exit"),
                     (main.ISLAND_TFS_LONG_1H_TAGS, "_island_long_4h_exit"), (main.BOOK_BARS_CELLS, "_book_bars_exit"), (main.MACDDIV_LONG_LIVE_CELLS, "_macddiv_long_1h_exit")):
        assert tags
        with monkeypatch.context() as m:
            m.setattr(main, "_island_4h_completed_bars", lambda df: df)
            m.setattr(main, fn, lambda *a, **k: fn)
            for t in tags:
                assert main._long_1h_exit(None, "A.NS", H, {"strategy": t}, None) == fn, t


def test_held_shares_are_first_in_the_daily_loop(world, monkeypatch):
    c, log = world
    hold(c, "BPCL.NS", tag="gap_and_go")
    seen = []
    real = main._scan_visit_items
    monkeypatch.setattr(main, "_scan_visit_items", lambda items: real([seen.append(k) or (k, v) for k, v in items]))
    main._run_swing_scan_pass(c)
    assert seen[:2] == ["BPCL.NS", "AAA.NS"]
