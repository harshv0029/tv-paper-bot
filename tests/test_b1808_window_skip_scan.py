"""B-1808: a windowed View 6 variant scanned outside its entry window must log the skip, not raise
UnboundLocalError on 'scan' (seen live 2026-12-02 09:19 IST). PAPER ONLY (shared fixture blocks Kotak)."""
import datetime as dt

import main
from tests.test_fno_atmchain_b1757 import ACTIVE
from tests.test_fno_momo_paper_b1676 import T0, db  # noqa: F401 (db autouse)


def test_window_skip_scan_logs_not_raises(db):
    v = next(x for x in ACTIVE if x.get("entry_window") == (600, 780))
    now = dt.datetime(2026, 11, 23, 9, 45)  # inside the paper entry window, before the variant's 10:00 start
    snap = {"ok": True, "groups": {}, "index_pct": {"NIFTY": 0.4}, "index_detail": {}}
    acts = main._fno_momo_step(db, now=now, snapshot=snap, now_ts=T0, variant=v, quote=lambda c, u: None)
    assert acts == []
    row = db.execute("SELECT entered, skip FROM fno_momo_scan_log WHERE tag = ?", (v["tag"],)).fetchone()
    assert row is not None and row[0] == 0 and row[1] == "skipped_outside_variant_window"
