import dataclasses
import json

import strategy_registry as sr
import strategy_registry_grossfill as gf


def test_fills_exact_only_and_never_overwrites(tmp_path, monkeypatch):
    base = next(s for s in sr.REGISTRY if s.metrics)

    def mk(nm, n, pf, g=0.0):
        return dataclasses.replace(base, name=nm, metrics=dataclasses.replace(base.metrics, n_trades=n, pfnet=pf, pfgross=g))

    rows = [mk("t_exact__x", 100, 1.2), mk("t_near__x", 100, 1.2), mk("t_has__x", 100, 1.2, 1.5), mk("t_none__x", 5, 1.2)]
    (tmp_path / "a.json").write_text(json.dumps({"rows": [
        {"tag": "t_exact__x", "n": 100, "pfnet": 1.205, "pfgross": 1.8},
        {"tag": "t_near__x", "n": 101, "pfnet": 1.2, "pfgross": 1.9},
        {"tag": "t_has__x", "n": 100, "pfnet": 1.2, "pfgross": 9.9}]}))
    monkeypatch.setattr(sr, "REGISTRY", rows)
    assert gf.apply(str(tmp_path)) == 1
    g = {s.name: s.metrics.pfgross for s in sr.REGISTRY}
    assert g == {"t_exact__x": 1.8, "t_near__x": 0.0, "t_has__x": 1.5, "t_none__x": 0.0}


def test_apply_on_real_registry_is_safe():
    before = sum(1 for s in sr.REGISTRY if s.metrics and not s.metrics.pfgross)
    gf.apply()
    assert sum(1 for s in sr.REGISTRY if s.metrics and not s.metrics.pfgross) <= before


def test_committed_file_matches_a_full_rescan():
    """B-2083: docs/registry_grossfill.json must equal a fresh scan (else: python3 strategy_registry_grossfill.py --write)."""
    assert json.load(open(gf.PRECOMPUTED)) == gf.precompute()


def test_import_time_apply_never_scans_and_file_is_not_an_artifact(monkeypatch):
    monkeypatch.setattr(gf, "_collect", lambda *a, **k: (_ for _ in ()).throw(AssertionError("full scan at import")))
    gf.apply()
    assert "backtest_data" not in gf.PRECOMPUTED
    tags = {r["tag"] for r in json.load(open(gf.PRECOMPUTED))["rows"]}
    done = {s.name for s in sr.REGISTRY if s.metrics and "exact reproduction, B-804" in (s.metrics.run_ref or "")}
    assert done == tags and tags


def test_precomputed_keeps_the_strict_match(tmp_path, monkeypatch):
    base = next(s for s in sr.REGISTRY if s.metrics)

    def mk(nm, n, pf, g=None):
        return dataclasses.replace(base, name=nm, metrics=dataclasses.replace(base.metrics, n_trades=n, pfnet=pf, pfgross=g))

    f = tmp_path / "p.json"
    f.write_text(json.dumps({"rows": [{"tag": t, "n": 10, "pfnet": 1.2, "pfgross": g, "file": "a.json"} for t, g in
                                      (("ok", 1.5), ("n", 1.5), ("pf", 1.5), ("has", 1.5), ("split", 1.5), ("split", 1.6))]}))
    monkeypatch.setattr(gf, "PRECOMPUTED", str(f))
    monkeypatch.setattr(sr, "REGISTRY", [mk("ok", 10, 1.21), mk("n", 11, 1.2), mk("pf", 10, 1.22), mk("has", 10, 1.2, 3.0),
                                         mk("split", 10, 1.2)])
    assert gf.apply() == 1
    assert [s.metrics.pfgross for s in sr.REGISTRY] == [1.5, None, None, 3.0, None]
    assert sr.REGISTRY[0].metrics.run_ref.endswith("; pfgross completed from a.json (exact reproduction, B-804)")


def test_missing_or_bad_file_fills_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(gf, "_collect", lambda *a, **k: (_ for _ in ()).throw(AssertionError("rescan")))
    bad = tmp_path / "bad.json"
    for body in (None, "{not json", '{"rows": [{"tag": "x"}]}', "[]"):
        if body is not None:
            bad.write_text(body)
        monkeypatch.setattr(gf, "PRECOMPUTED", str(bad))
        assert gf.apply() == 0
