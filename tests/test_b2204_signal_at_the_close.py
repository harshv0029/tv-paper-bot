"""B-2204: a signal fired at 15:30 IST waits for the next session's open; it was queued for the session just ended (21 since 1-Dec)."""
import datetime as dt
import os
import tempfile
from contextlib import closing

import pytest

import main


@pytest.mark.parametrize("hhmm,day", [((8, 40), "2026-12-17"), ((15, 29), "2026-12-17"), ((15, 30), "2026-12-18"),
                                      ((16, 10), "2026-12-18")])
def test_queued_session(monkeypatch, hhmm, day):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 17, *hhmm))
    monkeypatch.setattr(main, "_tick_open_override", lambda n, seg: False)
    with closing(main.get_db()) as conn:
        main._queue_open_trigger(conn, "swing", "BEL.NS", "t", 100.0, 95.0, None, 1)
        assert [r[0] for r in conn.execute("SELECT session_day FROM pending_open_triggers")] == [day]
