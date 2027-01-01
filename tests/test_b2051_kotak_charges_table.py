"""B-2051: real charges come from docs/kotak_charges_table.json (measured from Kotak's contract notes)."""
import datetime as dt
import json
import os

import main

TABLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "kotak_charges_table.json")


def test_code_rates_match_table():
    tbl = json.load(open(TABLE))
    for kind, r in tbl["categories"].items():
        if r is None:
            assert kind in main._CHARGE_RATES  # unverified: schedule default kept
            continue
        assert main._CHARGE_RATES[kind] == (r["stt_sell"], r["exch"], r["stamp_buy"]), kind
    assert main._GST_RATE == tbl["gst_rate"] and main._SEBI_FEE_RATE == tbl["sebi_rate"]


def test_option_stt_is_015_pct():
    assert main._CHARGE_RATES["nse_option"][0] == 0.0015
    assert main._CHARGE_RATES["bse_option"][0] == 0.0015


def test_titan_options_10dec_match_contract_note(monkeypatch):
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 10, 12, 0))
    # Kotak contract note 10-Dec: STT 33.00 + exch 15.58 + SEBI 0.05 + stamp 1.00 + GST 2.80 = 52.43
    est = main._estimate_statutory_charges_inr("nse_fo", "TITAN26DEC5200CE", "NRML", 22190.01, 21665.0)
    assert abs(est - 52.43) < 1.5, est


def test_sensex_options_02dec_match_contract_note(monkeypatch):
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 2, 12, 0))  # the BSE fee of that day, not the one from 1-Jan-2027 (B-2115)
    # Kotak contract note 02-Dec (BSE): STT 46.00 + exch 19.95 + SEBI 0.06 + stamp 1.00 + GST 3.60 = 70.61
    est = main._estimate_statutory_charges_inr("bse_fo", "SENSEX26D0382800PE", "NRML", 30843.0, 30512.99)
    assert abs(est - 70.61) < 1.5, est


def test_missing_table_keeps_defaults(tmp_path):
    before = dict(main._CHARGE_RATES)
    assert main._apply_kotak_charges_table(str(tmp_path / "none.json")) == 0
    assert main._CHARGE_RATES == before
