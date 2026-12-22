"""B-2074 (user 2026-12-21 "Yes fix that and re run"): the option premium proxy burns a trading day's theta inside the
375-minute session (session clock), not over 24 h. Research-only code; no live path imports option_premium_proxy."""
import datetime as dt
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import option_premium_proxy as P  # noqa: E402


def test_session_days_to_expiry_counts_session_time_and_weekdays():
    tue = dt.date(2026, 12, 22)
    # expiry day, 10:15 IST: 315 of 375 session minutes left
    assert P.session_days_to_expiry(dt.datetime(2026, 12, 22, 10, 15), tue) == pytest.approx(315 / 375 * 365 / 252)
    # Friday 15:30 -> next Tuesday: Mon + Tue sessions only (weekend is not a session)
    assert P.session_days_to_expiry(dt.datetime(2026, 12, 18, 15, 30), tue) == pytest.approx(2 * 365 / 252)
    # before the open counts the whole session
    assert P.session_days_to_expiry(dt.datetime(2026, 12, 22, 8, 0), tue) == pytest.approx(365 / 252)
    # a holiday is not a session
    assert P.session_days_to_expiry(dt.datetime(2026, 12, 18, 15, 30), tue, holidays=(dt.date(2026, 12, 21),)) \
        == pytest.approx(365 / 252)


def test_flat_session_burns_a_full_trading_day_of_theta():
    spots = [25000.0] * 76  # 09:15 -> 15:30 on 5m bars = 375 min
    d0 = P.session_days_to_expiry(dt.datetime(2026, 12, 21, 9, 15), dt.date(2026, 12, 24))  # 4 sessions
    prem = P.premium_series(spots, d0, 25000.0, "call", 0.13, 5.0)
    one_day = P.bs_price(25000.0, 25000.0, d0, 0.13) - P.bs_price(25000.0, 25000.0, d0 - 365 / 252, 0.13)
    assert prem[0] - prem[-1] == pytest.approx(one_day, rel=1e-6)
    cal = P.premium_series(spots, d0, 25000.0, "call", 0.13, 5.0, clock="calendar")
    assert (cal[0] - cal[-1]) < 0.3 * (prem[0] - prem[-1])  # the old clock under-burnt intraday theta


def test_unknown_clock_rejected_and_default_is_session():
    with pytest.raises(ValueError):
        P.premium_series([1.0, 1.0], 1.0, 1.0, clock="wall")
    a = P.simulate_long_option_trade([25000.0] * 20, 2.0, 50)
    b = P.simulate_long_option_trade([25000.0] * 20, 2.0, 50, clock="session")
    assert a["exit_premium"] == b["exit_premium"]


def test_replay_days_to_expiry_uses_session_clock():
    import pandas as pd
    import index_option_premium_replay as X
    ts = pd.Timestamp("2026-12-22 10:15")  # Tuesday = NIFTY weekly expiry day
    assert X.days_to_expiry(ts, 1, True) == pytest.approx(315 / 375 * 365 / 252)


def test_fetch_local_reads_repo_index_archive(monkeypatch):
    import index_option_trigger_research as R
    monkeypatch.setenv("INDEX_LOCAL", "1")
    df = R.fetch("^NSEI", "1h")
    assert df is not None and list(df.columns) == ["Date", "Open", "High", "Low", "Close", "Volume"]
    assert df["Date"].iloc[0].endswith("09:15:00+05:30")
    assert R.fetch("^NSEBANK", "1h") is None  # not archived
