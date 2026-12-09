"""B-1943 (2026-12-09): 72 View 6 paper rows (08-Dec + that morning) were lost at the 10:26 IST restart. (1) The Upstash
restore wrote rows back by id (INSERT OR REPLACE), overwriting different trades the git restore had just inserted at the
same ids. (2) The state-sync push read its remote copy through the contents API, which returns no body over 1 MB (the
file was 2.6 MB), so every push overwrote the branch copy with the local rows only. Recovered rows ship in docs/recovered."""
import base64
import json
import os

import main
from tests.test_b1770_view6_git_copy import _R, _insert, _t


def _db(monkeypatch, tmp_path, name):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / name))
    main.init_db()


def _rows():
    with main.closing(main.get_db()) as c:
        return {(r["tag"], r["contract"]): dict(r) for r in c.execute("SELECT * FROM fno_momo_paper_trades")}


def test_merge_never_overwrites_a_different_trade_sharing_its_id(monkeypatch, tmp_path):
    _db(monkeypatch, tmp_path, "a.db")
    with main.closing(main.get_db()) as c:
        _insert(c, _t("dec08", 8.0, "X", "closed", 8.0, 8.0))  # id 1, restored from git
        c.commit()
        # Upstash holds a different trade under the same id 1
        main._momo_paper_merge_into_db(c, [_t("other", 1.0, "Y", "closed", 1.0, 1.0, id_=1)])
    assert set(_rows()) == {("dec08", "X"), ("other", "Y")}


def test_upstash_restore_uses_key_merge_not_id_replace():
    src = open(os.path.join(os.path.dirname(main.__file__), "main.py")).read()
    i = src.index("B-1943: merged on the trade key, never INSERT OR REPLACE by id")
    assert "_momo_paper_merge_into_db(conn, rows)" in src[i:i + 600]
    assert src.index("_momo_paper_merge_into_db(conn, rows)", i) < src.index("INSERT OR REPLACE INTO {table}", i)


def test_push_reads_blob_when_file_over_1mb(monkeypatch, tmp_path):
    _db(monkeypatch, tmp_path, "b.db")
    with main.closing(main.get_db()) as c:
        _insert(c, _t("local", 5.0, "L"))
        c.commit()
    monkeypatch.setattr(main, "_git_tier_hydrated", {"fno_momo_paper_trades"})
    monkeypatch.setattr(main, "_git_tier_push_last_hash", {})
    monkeypatch.setenv("GITHUB_SYNC_TOKEN", "x")
    remote = {"rows": [_t("dec08", 8.0, "X", "closed", 8.0, 8.0)]}
    b64 = base64.b64encode(json.dumps(remote).encode()).decode()

    def get(url, **k):
        if url.endswith("/git/blobs/s1"):
            return _R(200, {"content": b64})
        return _R(200, {"sha": "s1", "content": "", "encoding": "none", "size": 2_650_379})

    put = {}
    monkeypatch.setattr(main.requests, "get", get)
    monkeypatch.setattr(main.requests, "put", lambda url, **k: put.update(k["json"]) or _R(200, {}))
    assert main._git_tier_push_side_branch("fno_momo_paper_trades")
    tags = {r["tag"] for r in json.loads(base64.b64decode(put["content"]))["rows"]}
    assert tags == {"dec08", "local"}  # the remote row survives


def test_push_aborts_when_big_body_unreadable(monkeypatch, tmp_path):
    _db(monkeypatch, tmp_path, "c.db")
    with main.closing(main.get_db()) as c:
        _insert(c, _t("local", 5.0, "L"))
        c.commit()
    monkeypatch.setattr(main, "_git_tier_hydrated", {"fno_momo_paper_trades"})
    monkeypatch.setattr(main, "_git_tier_push_last_hash", {})
    monkeypatch.setenv("GITHUB_SYNC_TOKEN", "x")
    monkeypatch.setattr(main.requests, "get", lambda url, **k: _R(200, {"sha": "s1", "content": "", "size": 2_000_000}))
    monkeypatch.setattr(main.requests, "put", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no overwrite")))
    assert main._git_tier_push_side_branch("fno_momo_paper_trades") is False


def test_restore_reads_recovered_rows(monkeypatch, tmp_path):
    _db(monkeypatch, tmp_path, "d.db")
    monkeypatch.setattr(main, "_git_tier_hydrated", set())

    def get(url, **k):
        if url.endswith(main._MOMO_PAPER_RECOVERED_PATH):
            return _R(200, {"rows": [_t("dec08", 8.0, "X", "closed", 8.0, 8.0)]})
        return _R(200, {"rows": [_t("b", 2.0, "Y")]})

    monkeypatch.setattr(main.requests, "get", get)
    assert main._momo_paper_git_restore("o/r")
    assert ("dec08", "X") in _rows()


def test_recovered_file_is_valid_and_clean():
    p = os.path.join(os.path.dirname(main.__file__), main._MOMO_PAPER_RECOVERED_PATH)
    rows = json.load(open(p))["rows"]
    assert len(rows) == 72 and all("id" not in r and r["tag"] and r["contract"] for r in rows)
    assert {r["day"] for r in rows} == {"2026-12-08", "2026-12-09"}
