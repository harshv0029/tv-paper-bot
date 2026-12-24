"""B-2194: the far out-of-the-money legs of SENSEX come in the same Kotak quote batch, reach View 7 and the tape, and never View 6."""
import datetime as dt
import time

import main

REAL_CHAIN = main._fno_kotak_chain
EXP = dt.date(2026, 12, 31)


def setup(monkeypatch, u="SENSEX"):
    rows = [(EXP, float(k), cp, f"{k}{cp}", 20) for k in range(80000, 86100, 100) for cp in ("CE", "PE")]
    asked = []
    monkeypatch.setattr(main, "_FNO_WINGS", {})
    monkeypatch.setattr(main, "_FNO_KOTAK_CONTRACTS", {u: {"segment": "bse_fo", "rows": rows}})
    monkeypatch.setattr(main, "_fno_kotak_contracts", lambda x: (rows, None))
    monkeypatch.setattr(main, "_fno_kotak_spot", lambda x: (83010.0, 0.1))
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 24, 11, 0))
    monkeypatch.setattr(main, "_fno_kotak_quote_rows", lambda toks, seg: asked.append(list(toks)) or {t: {"ltp": 50.0, "last_volume": 2000, "open_int": 100} for t in toks})
    return asked


def test_one_batch_and_the_band_itself_is_unchanged(monkeypatch):
    asked = setup(monkeypatch)
    rows, err = REAL_CHAIN("SENSEX")
    assert err is None and len(asked) == 1 and len(asked[0]) == 50 <= main.FNO_KOTAK_QUOTE_CHUNK
    assert {r["strikePrice"] for r in rows} == {float(k) for k in range(82000, 84100, 100)} and len(rows) == 42
    far = main._FNO_WINGS["SENSEX"]["rows"]
    assert sorted((r["strikePrice"], r["optionType"]) for r in far) == [(float(k), "PE") for k in range(81600, 82000, 100)] + [(float(k), "CE") for k in range(84100, 84500, 100)]


def test_no_wings_for_another_index_or_a_named_expiry(monkeypatch):
    asked = setup(monkeypatch, "NIFTY")
    REAL_CHAIN("NIFTY")
    assert len(asked[0]) == 42 and "NIFTY" not in main._FNO_WINGS
    asked = setup(monkeypatch)
    REAL_CHAIN("SENSEX", "31-Dec-2026")
    assert len(asked[0]) == 42 and "SENSEX" not in main._FNO_WINGS


def test_view7_and_the_tape_see_them_view6_does_not(monkeypatch):
    setup(monkeypatch)
    rows, _ = REAL_CHAIN("SENSEX")
    now = time.time()
    monkeypatch.setattr(main, "_FNO_ATMC_CACHE", {"ts": now, "chains": {"SENSEX": (rows, 83000.0)}})
    assert len(main._fno_ml_chains(now)["SENSEX"][0]) == 50 and len(main._fno_atm10_groups(now)["SENSEX"]) == 42
    assert len(main._FNO_ATMC_CACHE["chains"]["SENSEX"][0]) == 42
    p = main._fno_tape_payload({}, {}, {"SENSEX": (rows, 83000.0)}, now=main.ist_now())
    assert len(p["rows"]["SENSEX"]) == 42 and len(p["wings"]["SENSEX"]) == 8
    monkeypatch.setitem(main._FNO_WINGS, "SENSEX", dict(main._FNO_WINGS["SENSEX"], ts=now - 3600))
    assert len(main._fno_ml_chains(now)["SENSEX"][0]) == 42 and "wings" not in main._fno_tape_payload({}, {}, {"SENSEX": (rows, 83000.0)}, now=main.ist_now())
