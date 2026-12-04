"""B-1878: the Upstash table push runs on its own thread, not inside the scheduler tick."""
import inspect

import main


def test_push_loop_runs_sync_and_never_raises(monkeypatch):
    monkeypatch.setattr(main, "_GENERIC_PUSH_LOOP", {"runs": 0, "last_s": None, "last_end_ts": None, "last_error": None})
    calls, sleeps = [], []

    def boom():
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("upstash down")

    main._generic_mirror_push_loop(sleep=sleeps.append, rounds=3, sync=boom)
    assert len(calls) == 3 and len(sleeps) == 3
    assert main._GENERIC_PUSH_LOOP["runs"] == 3 and main._GENERIC_PUSH_LOOP["last_error"] is None
    assert all(1.0 <= s <= main.GENERIC_PUSH_EVERY_SECONDS for s in sleeps)
    assert "upstash_mirror_push" in main.SCAN_SLA_BUDGETS


def test_tick_skips_push_when_thread_runs():
    src = inspect.getsource(main._scheduler_tick)
    i = src.index("asyncio.to_thread(sync_generic_tables_external)")
    assert "if not _GENERIC_PUSH_THREAD_STARTED" in src[max(0, i - 400):i]


def test_health_shows_push_thread():
    st = main._git_tier_push_status()
    for k in ("upstash_push_thread", "upstash_push_last_s", "upstash_push_age_s", "upstash_push_last_error"):
        assert k in st
