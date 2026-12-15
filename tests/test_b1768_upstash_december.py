"""B-1768 (user 2026-11-30): from 01-Dec-2026 Upstash runs as before B-1709 - no off-hours pause (the optimised
B-1342/B-1569 closed-market slowdowns and the monthly budget still apply)."""
import datetime as dt

import main


def test_offhours_zero_ends_with_november(monkeypatch):
    monkeypatch.setattr(main, "_UPSTASH_OFFHOURS_ZERO_MONTHS", frozenset({"2026-11"}))  # conftest empties it
    assert main._upstash_offhours_zero(dt.datetime(2026, 11, 30, 23, 50)) is True  # after MCX close + 15 (B-2024)
    assert main._upstash_offhours_zero(dt.datetime(2026, 12, 1, 2, 0)) is False
    assert main._upstash_offhours_zero(dt.datetime(2026, 12, 5, 20, 0)) is False  # Saturday night

def test_shipped_months_are_empty_b1774():
    """B-1774 (user 2026-11-30 22:41 IST): the off-hours pause is removed now, until the user says otherwise."""
    import pathlib
    src = pathlib.Path(main.__file__).read_text()
    line = next(x for x in src.splitlines() if x.startswith("_UPSTASH_OFFHOURS_ZERO_MONTHS ="))
    assert line.split("=", 1)[1].strip() == "frozenset()"
    assert main._upstash_offhours_zero(dt.datetime(2026, 11, 30, 23, 0)) is False
