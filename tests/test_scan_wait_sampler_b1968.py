"""B-1968: read-only wait sampler for the equity sweep. Sections are tracked per thread, samples are keyed by the
innermost main.py function and the innermost frame, memory is bounded, and it never raises. No network."""
import sys
import threading
import time

import main


def _reset(monkeypatch):
    monkeypatch.setattr(main, "_SCAN_ACTIVE", {})
    monkeypatch.setattr(main, "_SCAN_WAIT_SAMPLES", {})
    monkeypatch.setattr(main, "_SCAN_WAIT_SAMPLER", {"started": True, "samples": 0, "error": None})  # no thread


def test_timed_call_marks_section_and_restores(monkeypatch):
    _reset(monkeypatch)
    seen = {}

    def inner():
        seen["inner"] = main._SCAN_ACTIVE.get(threading.get_ident())

    def outer():
        seen["outer"] = main._SCAN_ACTIVE.get(threading.get_ident())
        main._timed_call("fetch", inner)
        seen["after"] = main._SCAN_ACTIVE.get(threading.get_ident())
    assert main._timed_call("long_engine", outer) is None
    assert seen == {"outer": "long_engine", "inner": "fetch", "after": "long_engine"}
    assert threading.get_ident() not in main._SCAN_ACTIVE


def test_sample_keys_waiting_thread(monkeypatch):
    _reset(monkeypatch)
    ev, go = threading.Event(), threading.Event()

    def work():
        ev.set()
        go.wait(5)
    t = threading.Thread(target=lambda: main._timed_call("long_engine", work))
    t.start()
    ev.wait(5)
    time.sleep(0.05)
    assert main._scan_wait_sample_once() == 1
    go.set()
    t.join(5)
    s = main._scan_wait_summary()["sections"]["long_engine"]
    assert s["samples"] == 1
    key = s["top"][0][0]
    assert key.startswith("_timed_call <- threading.py:wait"), key  # innermost main.py fn <- where it waits


def test_bounded_keys_and_never_raises(monkeypatch):
    _reset(monkeypatch)
    monkeypatch.setattr(main, "SCAN_WAIT_MAX_KEYS", 2)
    me = threading.get_ident()
    main._SCAN_ACTIVE[me] = "s"
    frame = sys._getframe()
    for name in ("a", "b", "c", "d"):
        monkeypatch.setattr(main, "_scan_wait_key", lambda f, n=name: n)
        main._scan_wait_sample_once({me: frame})
    d = main._SCAN_WAIT_SAMPLES["s"]
    assert len(d) == 3 and d["(other)"] == 2
    monkeypatch.setattr(main, "_scan_wait_key", lambda f: 1 / 0)
    assert main._scan_wait_sample_once({me: frame}) == 0 and main._SCAN_WAIT_SAMPLER["error"]
