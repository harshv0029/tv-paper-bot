"""B-1940: paper-trade archive sync merges server rows into git (union, dedup), never freezes on a smaller server."""
import importlib.util
import json
import pathlib

_p = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "merge_paper_archive.py"
_spec = importlib.util.spec_from_file_location("merge_paper_archive", _p)
m = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m)
K = "tag,contract,opened_ts"


def _w(path, rows):
    path.write_text(json.dumps({"rows": rows}))


def test_smaller_dedup_server_still_adds_new_day(tmp_path):
    a = {"id": 1, "tag": "t", "contract": "C", "opened_ts": 10.0, "status": "open"}
    git = [a, dict(a, id=773), dict(a, id=1653)]  # B-1926 duplicate copies
    server = [dict(a, status="closed"), {"id": 2, "tag": "t", "contract": "D", "opened_ts": 20.0, "day": "2026-12-08"}]
    g, s = tmp_path / "g.json", tmp_path / "s.json"
    _w(g, git); _w(s, server)
    m.main(["x", str(g), str(s), K])
    rows = json.loads(g.read_text())["rows"]
    assert len(rows) == 2 and rows[0]["status"] == "closed" and rows[1]["day"] == "2026-12-08"


def test_server_partial_never_shrinks(tmp_path):
    git = [{"tag": "t", "contract": c, "opened_ts": float(i)} for i, c in enumerate("ABC")]
    g, s = tmp_path / "g.json", tmp_path / "s.json"
    _w(g, git); _w(s, git[:1])
    m.main(["x", str(g), str(s), K])
    assert len(json.loads(g.read_text())["rows"]) == 3


def test_bad_export_keeps_git(tmp_path):
    g, s = tmp_path / "g.json", tmp_path / "s.json"
    _w(g, [{"tag": "t", "contract": "A", "opened_ts": 1.0}]); s.write_text("<html>")
    before = g.read_text()
    m.main(["x", str(g), str(s), K])
    assert g.read_text() == before


def test_workflow_uses_merge():
    wf = (pathlib.Path(__file__).resolve().parents[1] / ".github/workflows/table-git-sync.yml").read_text()
    # View 6, View 7 and (B-1947) Views 8/9 archives, and the B-2104 list, all go through the union merge
    assert wf.count("scripts/merge_paper_archive.py") == 4 and "server $n < git $g" not in wf
    assert "/tmp/ffp.json tag,src_engine,symbol,src_entry_ts" in wf
