"""B-1865 (user 2026-12-03 "Yes sleep"): Upstash sleeps outside market hours every month; B-1711 catch-up thread."""
import datetime as dt
import pathlib
import threading

import main


def test_shipped_always_on():
    src = pathlib.Path(main.__file__).read_text()
    assert "\n_UPSTASH_OFFHOURS_ZERO_ALWAYS = True\n" in src


def test_always_sleeps_off_hours_any_month(monkeypatch):
    monkeypatch.setattr(main, "_UPSTASH_OFFHOURS_ZERO_ALWAYS", True)
    assert main._upstash_offhours_zero(dt.datetime(2026, 12, 3, 23, 50)) is True   # Thu night after MCX close + 15 (B-2024)
    assert main._upstash_offhours_zero(dt.datetime(2026, 12, 5, 11, 0)) is True    # Saturday
    assert main._upstash_offhours_zero(dt.datetime(2027, 1, 4, 8, 30)) is True     # before the window
    assert main._upstash_offhours_zero(dt.datetime(2026, 12, 4, 9, 0)) is False    # window opens 09:00
    assert main._upstash_offhours_zero(dt.datetime(2026, 12, 4, 23, 45)) is False  # closes MCX close + 15 (B-2024)
    assert main._upstash_offhours_zero(dt.datetime(2026, 12, 4, 23, 46)) is True


def test_flag_off_restores_month_gate(monkeypatch):
    monkeypatch.setattr(main, "_UPSTASH_OFFHOURS_ZERO_ALWAYS", False)
    assert main._upstash_offhours_zero(dt.datetime(2026, 12, 3, 21, 0)) is False


def test_catchup_runs_on_own_thread_once(monkeypatch):
    monkeypatch.setitem(main._UPSTASH_OFFHOURS, "catchup_pending", True)
    monkeypatch.setattr(main, "_UPSTASH_CATCHUP_BG", {"thread": None})
    gate = threading.Event()
    seen = []

    def fake(now=None):
        seen.append(threading.current_thread().name)
        gate.wait(5)
        return True

    monkeypatch.setattr(main, "_upstash_offhours_catchup", fake)
    assert main._upstash_offhours_catchup_bg() is True
    assert main._upstash_offhours_catchup_bg() is False  # one at a time
    gate.set()
    main._UPSTASH_CATCHUP_BG["thread"].join(5)
    assert seen == ["upstash-offhours-catchup"]


def test_catchup_bg_waits_while_asleep(monkeypatch):
    monkeypatch.setattr(main, "_UPSTASH_OFFHOURS_ZERO_ALWAYS", True)
    monkeypatch.setitem(main._UPSTASH_OFFHOURS, "catchup_pending", True)
    monkeypatch.setattr(main, "_UPSTASH_CATCHUP_BG", {"thread": None})
    assert main._upstash_offhours_catchup_bg(dt.datetime(2026, 12, 3, 23, 50)) is False
