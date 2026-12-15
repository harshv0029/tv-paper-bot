"""B-2024 (user 2026-12-15): Upstash stays awake 09:00 -> MCX close + 15 min on weekdays (MCX real orders mirror)."""
import datetime as dt

import pytest

import main

D = dt.datetime


@pytest.fixture(autouse=True)
def _no_special(monkeypatch):
    monkeypatch.setattr(main, "nse_special_session", lambda t: None)
    monkeypatch.setattr(main, "_UPSTASH_OFFHOURS_ZERO_ALWAYS", True)  # conftest opts tests out (B-1865)


@pytest.mark.parametrize("t,zero", [
    (D(2026, 12, 15, 8, 59), True),
    (D(2026, 12, 15, 9, 0), False),
    (D(2026, 12, 15, 21, 50), False),   # MCX evening
    (D(2026, 12, 15, 23, 45), False),   # close 23:30 + 15
    (D(2026, 12, 15, 23, 46), True),
    (D(2026, 12, 19, 21, 0), True),     # Saturday
])
def test_winter_window(t, zero):
    assert main._upstash_offhours_zero(t) is zero


def test_us_dst_close_crosses_midnight(monkeypatch):
    monkeypatch.setattr(main, "mcx_close_min", lambda d=None: 23 * 60 + 55)
    assert main._upstash_offhours_zero(D(2026, 6, 16, 0, 10)) is False   # Tue 00:10 after Mon session
    assert main._upstash_offhours_zero(D(2026, 6, 16, 0, 11)) is True
    assert main._upstash_offhours_zero(D(2026, 6, 15, 0, 5)) is True     # Mon 00:05 after Sunday: asleep


def test_close_error_falls_back_to_2345(monkeypatch):
    def boom(d=None):
        raise RuntimeError("x")
    monkeypatch.setattr(main, "mcx_close_min", boom)
    assert main._upstash_offhours_zero(D(2026, 12, 15, 23, 40)) is False
    assert main._upstash_offhours_zero(D(2026, 12, 15, 23, 50)) is True
