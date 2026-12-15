"""B-1985 (open-protect skips NSE holidays), B-1988 (single-flight F&O tick pass), B-1989 (order-log/F&O indexes)."""
import datetime as dt
import inspect
import sqlite3
import threading

import main

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _t(y, mo, d, h, mi, s=0):
    return dt.datetime(y, mo, d, h, mi, s, tzinfo=IST)


# ---- B-1985 ----
def test_regular_open_day_excludes_holiday_and_weekend():
    assert main._nse_regular_open_day(_t(2026, 12, 24, 9, 0))      # Thu
    assert not main._nse_regular_open_day(_t(2026, 12, 25, 9, 0))  # Fri, Christmas holiday
    assert not main._nse_regular_open_day(_t(2026, 12, 26, 9, 0))  # Sat


def test_next_arm_skips_holiday():
    # Thu 24-Dec after the window: next arm is Mon 28-Dec (Fri 25 holiday, weekend), not Fri 25-Dec.
    nxt = main._open_protect_next_arm(_t(2026, 12, 24, 10, 0))
    assert (nxt.year, nxt.month, nxt.day, nxt.hour, nxt.minute, nxt.second) == (2026, 12, 28, 9, 14, 55)


def test_next_arm_on_holiday_morning_does_not_fire_today():
    for now in (_t(2026, 12, 25, 9, 0), _t(2026, 12, 25, 9, 16)):
        nxt = main._open_protect_next_arm(now)
        assert nxt.date() == dt.date(2026, 12, 28)


def test_next_arm_regular_day_unchanged():
    assert main._open_protect_next_arm(_t(2026, 12, 24, 9, 0)) == _t(2026, 12, 24, 9, 14, 55)
    now = _t(2026, 12, 24, 9, 16)
    assert main._open_protect_next_arm(now) == now


def test_open_protect_window_false_on_holiday():
    assert main._in_open_protect_window(_t(2026, 12, 24, 9, 20))
    assert not main._in_open_protect_window(_t(2026, 12, 25, 9, 20))


def test_backcheck_sleep_holiday_keeps_base_cadence():
    base = float(main._UNPROTECTED_BACKCHECK_EVERY_SECONDS)
    assert main._unprotected_backcheck_next_sleep(_t(2026, 12, 25, 9, 16)) == base
    assert main._unprotected_backcheck_next_sleep(_t(2026, 12, 24, 9, 16)) == float(main._OPEN_PROTECT_EVERY_SECONDS)


# ---- B-1988 ----
def test_fo_tick_single_flight(monkeypatch):
    started, release = threading.Event(), threading.Event()
    calls = []

    def slow():
        calls.append(1)
        started.set()
        release.wait(5)

    monkeypatch.setattr(main, "_fo_tick_steps", slow)
    t = threading.Thread(target=main._fo_tick_steps_single)
    t.start()
    assert started.wait(5)
    assert main._fo_tick_steps_single() is False  # previous pass still running -> skipped
    release.set()
    t.join(5)
    assert len(calls) == 1
    monkeypatch.setattr(main, "_fo_tick_steps", lambda: calls.append(2))
    assert main._fo_tick_steps_single() is True  # lock released after the pass
    assert calls == [1, 2]


def test_fo_tick_lock_released_on_error(monkeypatch):
    def boom():
        raise RuntimeError("x")
    monkeypatch.setattr(main, "_fo_tick_steps", boom)
    try:
        main._fo_tick_steps_single()
    except RuntimeError:
        pass
    assert not main._fo_tick_inflight.locked()


def test_scheduler_tick_uses_single_flight_wrapper():
    src = inspect.getsource(main._scheduler_tick)
    assert "to_thread(_fo_tick_steps_single)" in src
    assert "to_thread(_fo_tick_steps)" not in src


# ---- B-1989 ----
def test_indexes_created():
    with main.closing(main.get_db()) as conn:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    for ix in ("idx_roe_symbol_ts", "idx_roe_order_id", "idx_roe_kts_event", "idx_roe_ts",
               "idx_rft_day_side", "idx_rft_leg_ts"):
        assert ix in names, ix


def test_order_event_symbol_lookup_uses_index():
    with main.closing(main.get_db()) as conn:
        plan = " ".join(str(tuple(r)) for r in conn.execute(
            "EXPLAIN QUERY PLAN SELECT * FROM real_order_events WHERE symbol = ? ORDER BY ts DESC", ("X",)))
    assert "idx_roe_symbol_ts" in plan
