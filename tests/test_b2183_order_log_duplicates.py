"""B-2183 (22-Dec: the order log held 58,663 rows, 15,034 different): two git restores running at once (the startup one is
left running after its 15 s limit, the push loop then retries) each added the full log. One restore at a time, and exact
copies (every field but id) are dropped on restore and in the sync."""
import json
import subprocess
import sys
import threading

import main


class _R:
    def __init__(self, rows, status=200):
        self.status_code, self._rows = status, rows

    def json(self):
        return {"rows": self._rows}

    def raise_for_status(self):
        pass


def _ev(i, **k):
    return {"id": i, "ts": float(i), "symbol": "A.NS", "leg": "sl", "event": "placed", "order_id": f"o{i}", "detail": "d", **k}


def _db(monkeypatch, tmp_path, live=True):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "o.db"))
    main.init_db()
    monkeypatch.setattr(main, "_git_tier_hydrated", set(t for t in main._GENERIC_MIRROR_GIT_TIER if t != "real_order_events"))
    monkeypatch.setattr(main, "_git_tier_unhydrated_since", {})
    if live:
        with main.closing(main.get_db()) as c:  # an order logged after the restart, before the restore finished
            c.execute("INSERT INTO real_order_events (ts, symbol, leg, event, order_id) VALUES (99.0, 'B.NS', 'entry', 'confirmed', 'x')")
            c.commit()


def _orders():
    with main.closing(main.get_db()) as c:
        return sorted(r[0] for r in c.execute("SELECT order_id FROM real_order_events"))


def test_two_restores_at_once_add_the_log_once(monkeypatch, tmp_path):
    _db(monkeypatch, tmp_path)
    log, both = [_ev(i) for i in range(1, 6)], threading.Barrier(2)

    def get(url, **k):
        if "/state-sync/" in url:
            return _R([], 404)
        try:
            both.wait(1.0)  # the old code: both threads are here before either has written a row
        except threading.BrokenBarrierError:
            pass
        return _R(log)
    monkeypatch.setattr(main.requests, "get", get)
    ts = [threading.Thread(target=main.hydrate_git_tier_tables) for _ in range(2)]
    [t.start() for t in ts]
    [t.join(20) for t in ts]
    assert _orders() == ["o1", "o2", "o3", "o4", "o5", "x"]
    assert "real_order_events" in main._git_tier_hydrated


def test_the_lock_is_free_again_after_a_failed_restore(monkeypatch, tmp_path):
    _db(monkeypatch, tmp_path)
    monkeypatch.setattr(main.requests, "get", lambda url, **k: 1 / 0)
    main.hydrate_git_tier_tables()
    assert "real_order_events" not in main._git_tier_hydrated
    monkeypatch.setattr(main.requests, "get", lambda url, **k: _R([_ev(1)]))
    main.hydrate_git_tier_tables()
    assert _orders() == ["o1", "x"]


def test_copies_already_in_the_archive_are_dropped_on_restore(monkeypatch, tmp_path):
    for live in (True, False):
        d = tmp_path / str(live)
        d.mkdir()
        _db(monkeypatch, d, live)
        rows = [_ev(1), dict(_ev(1), id=7), _ev(2), _ev(2, id=8, detail="other text")]
        monkeypatch.setattr(main.requests, "get", lambda url, **k: _R(rows if "/main/" in url else [dict(_ev(3)), dict(_ev(3), id=9)]))
        main.hydrate_git_tier_tables()
        assert [o for o in _orders() if o != "x"] == ["o1", "o2", "o2", "o3"]  # a row that differs in any field stays


def test_sync_script_drops_exact_copies_only(tmp_path):
    f = tmp_path / "t.json"
    rows = [_ev(1), _ev(2), dict(_ev(1), id=7), _ev(2, id=8, detail="other text")]
    f.write_text(json.dumps({"count": 4, "rows": rows, "synced_at_utc": "t"}))
    out = subprocess.run([sys.executable, "scripts/dedupe_table_rows.py", str(f)], capture_output=True, text=True)
    d = json.loads(f.read_text())
    assert out.returncode == 0 and "4 -> 3" in out.stdout
    assert [r["id"] for r in d["rows"]] == [1, 2, 8] and d["synced_at_utc"] == "t"
    before = f.read_bytes()
    subprocess.run([sys.executable, "scripts/dedupe_table_rows.py", str(f)], check=True)
    assert f.read_bytes() == before
    f.write_text("not json")
    assert subprocess.run([sys.executable, "scripts/dedupe_table_rows.py", str(f)]).returncode == 0 and f.read_text() == "not json"


def test_the_sync_workflow_runs_it():
    y = open(".github/workflows/table-git-sync.yml").read()
    assert y.index("dedupe_table_rows.py /tmp/$t.json") < y.index('"$t: no change"')
