"""B-2199: the git-push thread writes the scan counters every minute; after midnight, before the first scan, they still held the
day before. That wrote yesterday's totals under today, the first scan read them back, and "scans today" grew day after day."""
import datetime as dt
from contextlib import closing

import main

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _stored(c, day):
    return {r["tag"]: r["n"] for r in c.execute("SELECT tag, n FROM strategy_scan_counts WHERE day = ?", (day,))}


def test_yesterdays_counts_are_never_written_under_today(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    main._strategy_scan_counts.clear()
    now = [dt.datetime(2026, 12, 23, 15, 0, tzinfo=IST)]
    monkeypatch.setattr(main, "ist_now", lambda: now[0])
    with closing(main.get_db()) as c:
        for _ in range(5):
            main._record_strategy_scan("t")
        main._persist_strategy_scan_counts(c)
        now[0] = dt.datetime(2026, 12, 24, 0, 5, tzinfo=IST)
        main._persist_strategy_scan_counts(c)      # the push thread, no scan yet on the new day
        assert _stored(c, "2026-12-24") == {}
        main._restore_strategy_scan_counts(c)      # first swing pass of the day
        main._record_strategy_scan("t")
        main._persist_strategy_scan_counts(c)
        assert _stored(c, "2026-12-24") == {"t": 1} and _stored(c, "2026-12-23") == {"t": 5}
