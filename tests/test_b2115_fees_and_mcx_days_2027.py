"""B-2115: BSE's option fee of 1-Jan-2027 counts from that day only, and MCX's full closes of 2027 are shut days."""
import datetime as dt

import pytest

import main


def _on(monkeypatch, day):
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime.fromisoformat(day + "T12:00:00"))


def _bse(prod="NRML"):
    return main._estimate_statutory_charges_inr("bse_fo", "SENSEX27JAN83000CE", prod, 100_000, 100_000)


def test_bse_option_fee_changes_on_its_day(monkeypatch):
    _on(monkeypatch, "2026-12-31")
    old, nse = _bse(), main._estimate_statutory_charges_inr("nse_fo", "NIFTY27JAN26000CE", "NRML", 100_000, 100_000)
    _on(monkeypatch, "2027-01-01")
    assert _bse() - old == pytest.approx((0.000355 - 0.000325) * 200_000 * 1.18, abs=0.02)  # Rs 7.08 on Rs 2 lakh of premium
    assert main._estimate_statutory_charges_inr("nse_fo", "NIFTY27JAN26000CE", "NRML", 100_000, 100_000) == nse


@pytest.mark.parametrize("day,open_", [("2027-01-25", True), ("2027-01-26", False), ("2027-03-26", False), ("2026-12-25", False), ("2027-01-01", False), ("2027-01-04", True)])
def test_mcx_full_closes(day, open_):
    now = dt.datetime.fromisoformat(day + "T18:00:00")
    assert main.category_market_open("commodity", now) is open_ and main._mcx_session_live(now) is open_
