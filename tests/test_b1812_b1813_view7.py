"""B-1812: View 6 and View 7 viability ask only Max capital, Min profit, Min total %, Max rank; the rest is removed.
B-1813: View 7 positions table has a strategy dropdown and a Status column (Open position / Closed position)."""
import os
import tempfile
from contextlib import closing

import main


def _db(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "")


def test_hidden_keys_removed_view6_and_view7(monkeypatch):
    _db(monkeypatch)
    monkeypatch.setattr(main, "_fno_opt_viab_git_rows", lambda: [])
    raw = '[{"name":"S","enabled":true,"cap_min":1000,"cap_max":10000,"profit_max":5,"rank_from":2,"rank_to":5}]'
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO fno_option_viability (slots, saved_at, saved_by) VALUES (?, 1.0, 'v6')", (raw,))
        c.execute("INSERT INTO fno_ml_viability (slots, saved_at, saved_by) VALUES (?, 1.0, 'v7')", (raw,))
        c.commit()
        for reader in (main._fno_opt_viab_slots, main._fno_ml_viab_slots):  # View 6 since B-2291, View 7 since B-2347
            assert all(set(s) == {"name", "enabled", "pf_min", "min_trades", "max_hold_hrs"} and s["pf_min"] is None for s in reader(c)[0])


def test_view7_page():
    html = open(os.path.join(os.path.dirname(main.__file__), "static", "trade-view7.html"), encoding="utf-8").read()
    assert "viabSlots(7," in html and "Max capital ₹ &le;" not in html  # B-2347
    assert '<select id="strat">' in html and "<th>Status</th>" in html
    assert "Open position" in html and "Closed position" in html
    assert "Rank from" not in html and "Min cap ₹</th><th>Max cap" not in html.split("Daily net")[0]
