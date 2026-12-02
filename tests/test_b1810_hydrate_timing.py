"""B-1810: the first tick after a boot spent ~14 min in the untimed generic mirror sync; per-table restore time is
now recorded as tick phase "hydrate:<table>" (>= 1 s) and the sync itself as "sync_generic_tables_external"."""
import inspect

import main


def test_slow_table_restore_is_timed(monkeypatch):
    t = main._GENERIC_MIRROR_UPSTASH_TABLES[0]
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "http://fake")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "t")
    monkeypatch.setattr(main, "hydrate_git_tier_tables", lambda: None)
    clock = iter(range(0, 10_000, 5))
    monkeypatch.setattr(main.time, "time", lambda: float(next(clock)))
    monkeypatch.setattr(main, "_generic_hydrate_table", lambda conn, table: True)
    monkeypatch.setattr(main, "_generic_mirror_hydrated", set())
    monkeypatch.setitem(main._TICK_PHASES, "max", {})
    monkeypatch.setitem(main._TICK_PHASES, "day", main.ist_now().strftime("%Y-%m-%d"))
    monkeypatch.setitem(main._TICK_PHASES, "current", {})
    main.hydrate_generic_tables_from_external(only={t})
    assert f"hydrate:{t}" in main._TICK_PHASES["max"]


def test_tick_times_generic_sync():
    assert '"sync_generic_tables_external")' in inspect.getsource(main._scheduler_tick)


def _phases(monkeypatch):
    monkeypatch.setitem(main._TICK_PHASES, "max", {})
    monkeypatch.setitem(main._TICK_PHASES, "day", main.ist_now().strftime("%Y-%m-%d"))
    monkeypatch.setitem(main._TICK_PHASES, "current", {})


def test_hydrate_total_recorded(monkeypatch):
    t = main._GENERIC_MIRROR_UPSTASH_TABLES[0]
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "http://fake")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "t")
    monkeypatch.setattr(main, "_generic_hydrate_table", lambda conn, table: True)
    monkeypatch.setattr(main, "_generic_mirror_hydrated", set())
    _phases(monkeypatch)
    main.hydrate_generic_tables_from_external(only={t})
    assert "hydrate_total" in main._TICK_PHASES["current"]


def test_slow_table_push_is_timed(monkeypatch):
    """B-1810 (2026-12-02 boot): sync took 869 s but restores >= 1 s summed only 111 s, so pushes are timed too."""
    t = main._GENERIC_MIRROR_UPSTASH_TABLES[0]
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "http://fake")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "t")
    monkeypatch.setattr(main, "_generic_mirror_hydrated", {t})
    monkeypatch.setattr(main, "_generic_mirror_row_chunks", lambda rows: ["x"])
    monkeypatch.setattr(main, "_upstash_set", lambda *a, **k: None)
    monkeypatch.setattr(main, "_upstash_del", lambda *a, **k: None)
    monkeypatch.setattr(main, "_generic_mirror_last_hash", {})
    clock = iter(range(0, 10_000, 5))
    monkeypatch.setattr(main.time, "time", lambda: float(next(clock)))
    _phases(monkeypatch)
    main.sync_generic_tables_external(only={t})
    assert f"push:{t}" in main._TICK_PHASES["max"]
    assert "push_total" in main._TICK_PHASES["max"]
