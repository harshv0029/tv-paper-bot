"""B-2038: cheap census of retained module-level caches (reporting only) driven by the 60 s memory guard."""
import numpy as np
import pandas as pd
import pytest

import main


@pytest.fixture(autouse=True)
def _reset():
    main._CACHE_CENSUS.update(runs=0, top=[], last_error=None, _last_ts=0.0)
    yield
    main._CACHE_CENSUS.update(runs=0, top=[], last_error=None, _last_ts=0.0)


def _mb(pct):
    return main.RSS_LIMIT_MB * pct / 100


def test_bytes_walk_two_levels_and_ignores_deeper():
    df = pd.DataFrame({"a": np.zeros(1000)})
    b, n = main._census_bytes({"k": (1.0, df), "arr": np.zeros(500)})
    assert n == 2 and b >= 8000 + 4000
    assert main._census_bytes({"x": {"y": {"z": df}}}) == (0, 0)  # 3 levels deep: not walked


def test_census_ranks_a_planted_cache(monkeypatch):
    monkeypatch.setattr(main, "_B2038_TEST_CACHE", {i: pd.DataFrame({"c": np.zeros(200_000)}) for i in range(10)},
                        raising=False)
    top, total = main._cache_census()
    row = next(r for r in top if r["name"] == "main._B2038_TEST_CACHE")
    assert row["frames"] == 10 and row["mb"] >= 15 and total >= row["mb"]
    assert top == sorted(top, key=lambda r: -r["mb"])


def test_tick_only_at_high_rss_and_after_gap():
    main._cache_census_tick(1000.0, _mb(50))
    assert main._CACHE_CENSUS["runs"] == 0
    main._cache_census_tick(1000.0, _mb(70))
    st = main._cache_census_snapshot()
    assert st["runs"] == 1 and st["seconds"] is not None and not any(k.startswith("_") for k in st)
    main._cache_census_tick(1000.0 + main.CACHE_CENSUS_GAP_S - 1, _mb(80))
    assert main._CACHE_CENSUS["runs"] == 1
    main._cache_census_tick(1000.0 + main.CACHE_CENSUS_GAP_S, _mb(80))
    assert main._CACHE_CENSUS["runs"] == 2


def test_error_is_swallowed(monkeypatch):
    monkeypatch.setattr(main, "_cache_census", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    main._cache_census_tick(1000.0, _mb(70))
    assert main._CACHE_CENSUS["last_error"].startswith("RuntimeError")


def test_guard_tick_drives_it_and_health_block_exposes_it(monkeypatch):
    seen = []
    monkeypatch.setattr(main, "_cache_census_tick", lambda now, rss: seen.append(rss))
    monkeypatch.setitem(main._MEMORY_GUARD_STATE, "last_ts", 0.0)
    main._memory_guard_tick(now=10_000.0, rss_mb=_mb(40), trim=lambda: None, pressure=lambda **k: None)
    assert seen == [_mb(40)]
    assert "cache_census" in main._memory_pressure_check(now_mb=_mb(10), trim=False)
