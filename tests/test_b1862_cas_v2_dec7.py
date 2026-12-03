"""B-1862 (user 2026-12-03 "CAS system is changing from 7th Dec 2026"): NSE's revised Closing Auction Session.
Continuous cash trading ends 15:15 IST until 06-Dec-2026 and 15:30 IST from 07-Dec-2026 (CAS 15:30-15:40), so the
exchange SL purge / no-SL-placement window and the swing breach market-sell window move with it."""
import datetime as dt
import kotak_real_orders
import main

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _t(y, mo, d, h, m):
    return dt.datetime(y, mo, d, h, m, tzinfo=IST)


def test_cas_start_moves_on_dec_7():
    assert kotak_real_orders.nse_cas_start_min(dt.date(2026, 12, 4)) == 15 * 60 + 15  # Friday, old rules
    assert kotak_real_orders.nse_cas_start_min(dt.date(2026, 12, 7)) == 15 * 60 + 30  # Monday, new rules
    assert kotak_real_orders.nse_cas_start_min(dt.date(2027, 1, 4)) == 15 * 60 + 30
    assert main._nse_cas_start_time(_t(2026, 12, 7, 10, 0)) == dt.time(15, 30)
    assert main._nse_cas_start_time(_t(2026, 12, 3, 10, 0)) == dt.time(15, 15)


def test_purge_window_before_dec_7_unchanged():
    assert main._exchange_purge_window(_t(2026, 12, 4, 15, 14)) is False
    assert main._exchange_purge_window(_t(2026, 12, 4, 15, 15)) is True


def test_purge_window_from_dec_7_starts_1530():
    for m in (15, 20, 29):
        assert main._exchange_purge_window(_t(2026, 12, 7, 15, m)) is False  # continuous trading, SLs still rest
    assert main._exchange_purge_window(_t(2026, 12, 7, 15, 30)) is True  # CAS: SL/SL-M cancelled and rejected
    assert main._exchange_purge_window(_t(2026, 12, 8, 9, 14)) is True
    assert main._exchange_purge_window(_t(2026, 12, 8, 9, 15)) is False


def test_in_closing_session_follows_the_date():
    assert kotak_real_orders._in_closing_session(_t(2026, 12, 7, 15, 20)) is False
    assert kotak_real_orders._in_closing_session(_t(2026, 12, 7, 15, 30)) is True
    assert kotak_real_orders._in_closing_session(_t(2026, 12, 4, 15, 20)) is True
