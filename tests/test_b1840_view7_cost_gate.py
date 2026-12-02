"""B-1840 (2026-12-02): View 7 cost gate - a structure opens only when its round-trip cost (0.8% of every leg's entry
premium) is at most MAX_COST_SHARE (5%) of its capital; a gated entry is logged as skipped_cost_share."""
import datetime as dt
import os
import tempfile
from contextlib import closing

import pytest

import fno_multileg as fml
import main

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
T = dt.datetime(2026, 12, 2, 11, 0, tzinfo=IST)
T0 = 1_800_000_000.0
DSP2 = next(v for v in fml.VARIANTS if v["structure"] == "dspread" and v["k"] == 2 and v["exit"] == "trail2_hold15")
IFLY = next(v for v in fml.VARIANTS if v["structure"] == "ifly" and v["filter"] == "all")


def _rows(far_px):
    """ATM 25000 CE at 100; every other CE at far_px (sets the 2-strike spread's debit); PEs mirror."""
    out = []
    for k in range(24800, 25250, 50):
        for ot in ("CE", "PE"):
            px = 100.0 if k == 25000 else far_px
            out.append({"contract": f"NIFTY 02-Dec-2026 {k} {ot}", "strikePrice": float(k), "optionType": ot,
                        "lastPrice": px, "expiryDate": "02-Dec-2026"})
    return out


@pytest.fixture(autouse=True)
def db(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda **k: None)
    monkeypatch.setattr(main, "_fno_lot_size_cached", lambda u, *a, **k: 75)
    main._FNO_ML_PREM_HIST.clear()
    yield


def _cand(rows):
    ce = next(r for r in rows if r["strikePrice"] == 25000.0 and r["optionType"] == "CE")
    return {"underlying": "NIFTY", "contract": ce["contract"], "lastPrice": ce["lastPrice"], "row": ce}


def test_constant_and_cost_share():
    assert fml.MAX_COST_SHARE == 0.05
    rows = _rows(90.0)   # debit 10, cost (100 + 90) x 0.8% = 1.52 -> 15.2% of debit
    legs = [fml.leg(rows[0], 1)]
    assert fml.cost_share(DSP2, [dict(legs[0], entry=0.0)]) == 1.0   # no capital never opens


def test_high_cost_spread_built_none_with_reason():
    rows = _rows(90.0)
    assert fml.build(DSP2, rows, 25000.0, cand_row=_cand(rows)["row"]) == (None, "skipped_cost_share")


def test_low_cost_spread_builds():
    rows = _rows(20.0)   # debit 80, cost 120 x 0.8% = 0.96 -> 1.2% of debit
    legs, why = fml.build(DSP2, rows, 25000.0, cand_row=_cand(rows)["row"])
    assert why is None and fml.cost_share(DSP2, legs) == round(0.96 / 80, 6)


def test_v6_hook_logs_skip_and_does_not_open(monkeypatch):
    seen = []
    monkeypatch.setattr(main, "_fno_ml_skip", lambda tag, why, ts: seen.append((tag, why)))
    rows = _rows(90.0)
    with closing(main.get_db()) as c:
        acts = main._fno_ml_on_v6_entry(c, DSP2["parent"], _cand(rows), now=T, now_ts=T0,
                                        chains={"NIFTY": (rows, 25000.0)})
        assert acts == [] and main._fno_ml_open_row(c, DSP2["tag"]) is None
    assert (DSP2["tag"], "skipped_cost_share") in seen


def test_v6_hook_opens_low_cost_spread():
    rows = _rows(20.0)
    with closing(main.get_db()) as c:
        acts = main._fno_ml_on_v6_entry(c, DSP2["parent"], _cand(rows), now=T, now_ts=T0,
                                        chains={"NIFTY": (rows, 25000.0)})
        assert DSP2["tag"] in {a["tag"] for a in acts} and main._fno_ml_open_row(c, DSP2["tag"]) is not None


def test_time_driven_ifly_gated_by_capital_measure(monkeypatch):
    seen = []
    monkeypatch.setattr(main, "_fno_ml_skip", lambda tag, why, ts: seen.append((tag, why)))
    # B-1801 fixture shape: sold 100+100, bought wings 40+40 -> capital = wing 150 - credit 120 = 30;
    # cost 280 x 0.8% = 2.24 = 7.5% of capital > 5% -> gated
    out = []
    for k in range(24800, 25250, 50):
        for ot in ("CE", "PE"):
            d = (k - 25000) / 50.0
            px = max(5.0, 100.0 - 20 * d if ot == "CE" else 100.0 + 20 * d)
            out.append({"contract": f"NIFTY 02-Dec-2026 {k} {ot}", "strikePrice": float(k), "optionType": ot,
                        "lastPrice": px, "expiryDate": "02-Dec-2026"})
    assert fml.build(IFLY, out, 25000.0) == (None, "skipped_cost_share")
    with closing(main.get_db()) as c:
        for i in range(0, 13):
            main._fno_ml_step(c, now=T.replace(minute=i), now_ts=T0 + i * 60,
                              chains={"NIFTY": ([dict(r, lastPrice=r["lastPrice"] + (3.0 - i * 0.1 if i < 12 else 0))
                                                 for r in out], 25000.0)}, pct={"NIFTY": 0.2})
        assert main._fno_ml_open_row(c, IFLY["tag"]) is None
    assert (IFLY["tag"], "skipped_cost_share") in seen
