"""B-2085: the registry reads the pooled book 7-12 cells from docs/registry_book789.json.gz at import instead of ~144 MB of
result files. The file must equal a fresh scan, and a missing or outdated file must fall back to the scan."""
import gzip
import json

import strategy_registry as sr
import strategy_registry_book789 as b


def test_file_equals_fresh_scan_and_import_does_not_scan(monkeypatch):
    with gzip.open(b.PRECOMPUTED, "rt") as fh:
        saved = json.load(fh)
    fresh = b.precompute()
    assert saved["source_files"] == fresh["source_files"] and saved["cells"], "stale: python3 strategy_registry_book789.py --write"
    assert saved == json.loads(json.dumps(fresh)), "stale: run python3 strategy_registry_book789.py --write"
    full = b._pooled_cells()

    def no_scan():
        raise AssertionError("the import path read the result files")

    monkeypatch.setattr(b, "_load", no_scan)
    assert b._cells() == full
    monkeypatch.setattr(sr, "REGISTRY", [])
    before = dict(b.RET_PER_DAY)
    rows = b.build()
    assert len(rows) == len(full) and [r.name for r in rows] == [c[0] for c in full] and b.RET_PER_DAY == before


def test_missing_or_outdated_file_falls_back_to_the_scan(monkeypatch, tmp_path):
    marker = [["t"]]
    monkeypatch.setattr(b, "_pooled_cells", lambda: marker)
    monkeypatch.setattr(b, "_source_files", lambda: [["new_result.json", 1]])
    assert b._cells() is marker  # a result file was added or changed
    monkeypatch.setattr(b, "PRECOMPUTED", str(tmp_path / "none.json.gz"))
    assert b._cells() is marker
