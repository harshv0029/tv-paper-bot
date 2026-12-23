"""B-2114: after a restart the bot can say why, also when Upstash refused the heartbeat (nights, spent budget)."""
import json

import pytest

import main

T0 = 1_800_000_000.0


class File:
    """The state-sync file."""
    def __init__(self):
        self.doc, self.writes, self.reads, self.box = {}, 0, 0, []

    def __call__(self, doc=None, sha=None, timeout=8, path=None):
        if path == main.RESTART_BLACKBOX_PATH:
            return {"rows": self.box}, None
        if doc is None:
            self.reads += 1
            return json.loads(json.dumps(self.doc)), "sha"
        assert sha == "sha"
        self.doc, self.writes = json.loads(json.dumps(doc)), self.writes + 1
        return doc, None


def _boot(monkeypatch, ts, commit="c1", rss=1000.0, upstash_beat=0.0):
    monkeypatch.setattr(main, "_BOOT_TS", ts)
    monkeypatch.setattr(main, "_loop_heartbeat_ts", ts + 200)
    monkeypatch.setattr(main, "_render_commit", lambda: commit)
    monkeypatch.setattr(main, "_current_rss_mb", lambda: rss)
    monkeypatch.setattr(main, "_RESTART_STATE", {"boot_logged": False, "last_beat": upstash_beat, "peak_rss_now": 0.0, "last_event": None})
    monkeypatch.setattr(main, "_RESTART_GIT", {"read": False, "last_try": 0.0, "last_ok": 0.0, "events": [], "error": None})


@pytest.mark.parametrize("commit,rss,stop,cause", [
    ("c2", 1000.0, True, "deploy"), ("c1", 1000.0, True, "stopped_by_platform"), ("c1", 1900.0, False, "oom_suspect"),
    ("c1", 1000.0, False, "died_without_stop_signal")])
def test_the_four_causes_are_told_apart(monkeypatch, commit, rss, stop, cause):
    f = File()
    _boot(monkeypatch, T0, rss=rss)
    assert main._restart_git_tick(T0 + 200, f)["cause_guess"] == "unknown_no_prior_heartbeat"
    if stop:
        monkeypatch.setattr(main.time, "time", lambda: T0 + 900)
        assert main._restart_git_stop_signal(io=f) is True
    _boot(monkeypatch, T0 + 1000, commit=commit)
    ev = main._restart_git_tick(T0 + 1200, f)
    assert ev["cause_guess"] == cause and bool(ev["prev_stop_signal_ist"]) is stop
    assert ev["prev_rss_now_mb"] == rss and len(f.doc["events"]) == 2
    assert main._restart_git_tick(T0 + 1300, f) is None and len(f.doc["events"]) == 2  # a boot is logged once


def test_it_writes_little_and_only_when_needed(monkeypatch):
    f = File()
    _boot(monkeypatch, T0)
    assert main._restart_git_tick(T0 + 60, f) is None and f.reads == 0  # the old instance speaks first
    main._restart_git_tick(T0 + 200, f)
    for i in range(1, 121):  # two hours with Upstash refusing the heartbeat
        main._restart_git_tick(T0 + 200 + 60 * i, f)
    assert f.writes == 1 + 8
    for i in range(121, 241):  # two hours with Upstash awake
        main._RESTART_STATE["last_beat"] = T0 + 200 + 60 * i
        main._restart_git_tick(T0 + 200 + 60 * i, f)
    assert f.writes == 9
    monkeypatch.setattr(main, "_current_rss_mb", lambda: 1800.0)
    main._RESTART_STATE["last_beat"] = T0 + 20000
    main._restart_git_tick(T0 + 20000, f)
    assert f.writes == 10 and f.doc["beat"]["rss_now_mb"] == 1800.0  # memory near the limit is written at once


def test_an_older_instance_never_overwrites_a_newer_one(monkeypatch):
    f = File()
    f.doc = {"beat": {"boot_ts": T0 + 500}, "events": []}
    _boot(monkeypatch, T0)
    assert main._restart_git_tick(T0 + 700, f) is None and main._restart_git_stop_signal(io=f) is False
    assert f.writes == 0


def test_newer_upstash_figures_are_used_with_the_stop_signal(monkeypatch):
    f = File()
    f.doc = {"beat": {"boot_ts": T0 - 9000, "last_alive_ts": T0 - 800, "commit": "c1", "rss_now_mb": 900}, "events": []}
    _boot(monkeypatch, T0)
    main._RESTART_STATE["last_event"] = {"downtime_s_max": 30.0, "cause_guess": "oom_suspect", "prev_rss_now_mb": 1950}
    ev = main._restart_git_tick(T0 + 200, f)
    assert (ev["cause_guess"], ev["prev_rss_now_mb"], ev["last_seen_by"]) == ("oom_suspect", 1950, "upstash")


def test_a_hanging_or_failing_store_never_blocks_the_stop(monkeypatch):
    import threading
    _boot(monkeypatch, T0)
    ev = threading.Event()
    assert main._restart_git_stop_signal(0.2, io=lambda *a, **k: ev.wait(5)) is False
    ev.set()
    assert main._restart_git_stop_signal(1, io=lambda *a, **k: 1 / 0) is False


def test_no_token_no_call(monkeypatch):
    monkeypatch.delenv("GITHUB_SYNC_TOKEN", raising=False)
    monkeypatch.setattr(main.requests, "get", lambda *a, **k: pytest.fail("no call expected"))
    assert main._restart_git_tick() is None and main._restart_git_stop_signal() is False


def test_history_page_shows_it():
    assert "git_events" in main.restart_history()


def test_the_helpers_record_names_the_cause(monkeypatch):
    f = File()
    _boot(monkeypatch, T0)
    main._restart_git_tick(T0 + 200, f)
    f.box = [{"boot_ts": 1.0, "reason": "memory_near_limit"}, {"boot_ts": T0, "reason": "whole_process_frozen", "ist": "x", "stacks": "S" * 9000}]
    _boot(monkeypatch, T0 + 9000)
    ev = main._restart_git_tick(T0 + 9200, f)
    assert ev["cause_guess"] == "whole_process_frozen" and len(ev["blackbox"]["stacks"]) == 1500
