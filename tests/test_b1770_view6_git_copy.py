"""B-1770 (user 2026-11-30): View 6 paper trades keep a git copy like the View 4 ledger (B-1564): Upstash stays the
primary restore; Render pushes a merged copy to state-sync and the boot restore merges state-sync + the main archive."""
import pytest
from fastapi import HTTPException

import main


class _R:
    def __init__(self, code, body=None):
        self.status_code, self._b = code, body

    def json(self):
        return self._b

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


def _t(tag, ts, contract, status="open", last=1.0, close=None, id_=None):
    return {"id": id_, "tag": tag, "day": "2026-11-27", "status": status, "contract": contract, "underlying": "NIFTY",
            "option_type": "CE", "opened_ts": ts, "entry_price": 100.0, "peak_price": 110.0, "stop_price": 98.0,
            "last_ts": last, "close_ts": close}


def _insert(c, r):
    keep = {k: v for k, v in r.items() if k != "id" and v is not None}
    c.execute(f"INSERT INTO fno_momo_paper_trades ({','.join(keep)}) VALUES ({','.join('?' for _ in keep)})",
              tuple(keep.values()))


def test_merge_union_closed_wins_ids_dropped():
    remote = [_t("a", 1.0, "X", "closed", 5.0, 5.0, id_=7), _t("b", 2.0, "Y", id_=8)]
    local = [_t("a", 1.0, "X", "open", 9.0, id_=1), _t("c", 3.0, "Z", id_=2)]
    got = {(r["tag"], r["contract"]): r for r in main._git_tier_merge_rows("fno_momo_paper_trades", remote, local)}
    assert set(got) == {("a", "X"), ("b", "Y"), ("c", "Z")}
    assert got[("a", "X")]["status"] == "closed"  # a stale open copy never re-opens a closed trade
    assert all("id" not in r for r in got.values())


def test_restore_merges_state_sync_and_main_into_wiped_table(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "v6.db"))
    main.init_db()
    monkeypatch.setattr(main, "_git_tier_hydrated", set())
    with main.closing(main.get_db()) as c:  # post-restart: one new open trade, plus a stale open copy of a closed one
        _insert(c, _t("new", 50.0, "N"))
        _insert(c, _t("a", 1.0, "X", "open", 2.0))
        c.commit()
    side = [_t("a", 1.0, "X", "closed", 5.0, 5.0, id_=3)]
    arch = [_t("b", 2.0, "Y", "closed", 4.0, 4.0, id_=1), _t("a", 1.0, "X", "open", 1.0, id_=2)]
    urls = []

    def get(url, **k):
        urls.append(url)
        return _R(200, {"rows": side if "/state-sync/" in url else arch})

    monkeypatch.setattr(main.requests, "get", get)
    assert main._momo_paper_git_restore("o/r")
    assert any("/state-sync/docs/tables/fno_momo_paper_trades.json" in u for u in urls)
    assert any("/main/docs/tables/fno_momo_paper_trades.json" in u for u in urls)
    with main.closing(main.get_db()) as c:
        rows = {(r["tag"], r["contract"]): dict(r) for r in c.execute("SELECT * FROM fno_momo_paper_trades")}
    assert set(rows) == {("new", "N"), ("a", "X"), ("b", "Y")}
    assert rows[("a", "X")]["status"] == "closed"
    assert "fno_momo_paper_trades" in main._git_tier_hydrated
    # a second restore adds nothing (no duplicates)
    monkeypatch.setattr(main, "_git_tier_hydrated", set())
    main._momo_paper_git_restore("o/r")
    with main.closing(main.get_db()) as c:
        assert c.execute("SELECT COUNT(*) FROM fno_momo_paper_trades").fetchone()[0] == 3


def test_restore_failure_blocks_push_and_export(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "v6b.db"))
    main.init_db()
    monkeypatch.setattr(main, "_git_tier_hydrated", set())
    monkeypatch.setattr(main.requests, "get", lambda url, **k: _R(500))
    monkeypatch.setenv("GITHUB_SYNC_TOKEN", "x")
    monkeypatch.setattr(main.requests, "put", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no push")))
    assert main._git_tier_push_side_branch("fno_momo_paper_trades") is False
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "")
    with pytest.raises(HTTPException):
        main.fno_momo_paper_export()
    monkeypatch.setattr(main.requests, "get", lambda url, **k: _R(404))
    main._momo_paper_git_restore("o/r")
    assert main.fno_momo_paper_export()["count"] == 0


def test_registered_in_push_tables_and_upstash_mirror():
    assert "fno_momo_paper_trades" in main._GIT_TIER_PUSH_TABLES
    assert "fno_momo_paper_trades" in main._GENERIC_MIRROR_UPSTASH_TABLES  # Upstash stays the primary copy
