"""B-2248: the View 6 scan log outgrew GitHub's 100 MB file limit and blocked the git backup of every table."""
import json
import os
import subprocess
import sys

import fno_scan_compact as fsc
import main

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAT = [{"contract": f"NIFTY {25000 + 50 * i} CE 22-Dec-2026", "skip": "skipped_a" if i % 3 else "skipped_b"} for i in range(30)]


def test_counts_per_reason_are_kept_and_other_fields_untouched():
    out = fsc.compact(FAT + [{"underlying": "NIFTY", "skip": "x", "futvol": {"v": 1}}])
    assert {c["skip"]: c.get("n") for c in out} == {"skipped_b": 10, "skipped_a": 20, "x": None}
    assert out[-1] == {"underlying": "NIFTY", "skip": "x", "futvol": {"v": 1}}
    assert fsc.compact(out) == out  # running it again changes nothing
    assert fsc.compact(None) == [] and fsc.compact([{"contract": None, "skip": "w"}])[0]["n"] == 1


def test_the_bot_writes_the_short_form(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "_remark", lambda *a, **k: None)
    with main.closing(main.get_db()) as conn:
        conn.execute("DELETE FROM fno_momo_scan_log")
        main._fno_momo_scan_log(conn, "t_b2248", "2026-12-29", {"ts": 1.0, "skip": "skipped_a", "checked": FAT})
        conn.commit()
        got = conn.execute("SELECT checked FROM fno_momo_scan_log WHERE tag = 't_b2248'").fetchone()[0]
        conn.execute("DELETE FROM fno_momo_scan_log")
        conn.commit()
    assert sum(c["n"] for c in json.loads(got)) == 30 and len(got) < len(json.dumps(FAT)) / 5


def test_command_shrinks_a_table_and_leaves_a_bad_file(tmp_path):
    f = tmp_path / "t.json"
    row = {"id": 1, "tag": "t", "skip": None, "candidate": None, "checked": json.dumps(FAT)}
    f.write_text(json.dumps({"count": 2, "rows": [row, dict(row, id=2, checked=None)]}))
    subprocess.run([sys.executable, os.path.join(ROOT, "fno_scan_compact.py"), str(f)], check=True)
    d = json.loads(f.read_text())
    assert [r["id"] for r in d["rows"]] == [1, 2] and d["rows"][1]["checked"] is None
    assert json.loads(d["rows"][0]["checked"]) == fsc.compact(FAT)
    f.write_text("{broken")
    assert fsc.main(str(f)) == 0 and f.read_text() == "{broken"


def test_workflow_compacts_and_one_big_file_never_blocks_the_rest():
    y = open(os.path.join(ROOT, ".github/workflows/table-git-sync.yml")).read()
    assert "python3 fno_scan_compact.py /tmp/$t.json" in y
    assert y.index("-size +95M") < y.index("git add docs/tables")
