"""B-1876: lot sizes are per expiry (Kotak 2026-12-04: SENSEX Dec-2026 = 20, Jan-2027 on = 25)."""
import datetime as dt

import main


def _rows():
    d = dt.date
    return [(d(2026, 12, 10), 83300.0, "CE", "1", 20), (d(2026, 12, 17), 83300.0, "CE", "2", 20),
            (d(2027, 1, 7), 83300.0, "CE", "3", 25), (d(2027, 1, 14), 83300.0, "CE", "4", 25),
            (d(2027, 1, 28), 83300.0, "CE", "5", 25), (d(2026, 12, 3), 83300.0, "CE", "0", 20)]


def test_lot_for_uses_the_contract_expiry(monkeypatch):
    monkeypatch.setattr(main, "_FNO_KOTAK_CONTRACTS", {"SENSEX": {"day": "x", "rows": _rows()}})
    monkeypatch.setattr(main, "_fno_lot_size_cached", lambda u, **k: 99)
    assert main._fno_lot_for("SENSEX", "SENSEX 83300 CE 10-Dec-2026") == 20
    assert main._fno_lot_for("sensex", "07-Jan-2027") == 25
    assert main._fno_lot_for("SENSEX", '[{"expiry": "17-Dec-2026"}]') == 20  # View 7 legs JSON
    assert main._fno_lot_for("SENSEX", "01-Mar-2027") == 99  # expiry not cached -> underlying lot
    assert main._fno_lot_for("NIFTY", "08-Dec-2026") == 99
    assert main._fno_lot_for("SENSEX", None) == 99


def test_fallback_takes_nearest_expiry_not_most_common(monkeypatch):
    monkeypatch.setattr(main, "_FNO_LOT_CACHE", {})
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 4, 11, 0))
    lot = main._fno_lot_size_cached("SENSEX", resolver=lambda k: (None, "no future"), chain=lambda k: (_rows(), None))
    assert lot == 20  # 3 Jan rows (25) outnumber the 2 upcoming Dec rows (20); the nearest expiry wins
