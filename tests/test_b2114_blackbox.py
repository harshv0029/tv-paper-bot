"""B-2114: the helper process records a frozen bot from outside, even when no Python code of the bot can run."""
import json
import os
import signal
import subprocess
import sys
import textwrap

import pytest

import restart_blackbox as b


def test_reasons_and_limits():
    st = b.State(0, 2048)
    assert st.reason(500, 900) is None  # no letter yet = still starting
    st.feed(b"WL", 500)
    assert st.reason(580, 900) is None
    assert st.reason(591, 900) == "whole_process_frozen" and st.reason(600, 900) is None  # once
    st.feed(b"W", 700)
    assert st.reason(701, 900) == "event_loop_frozen"
    st.feed(b"WL", 800)
    assert st.reason(801, 2048 * 0.93) == "memory_near_limit"
    st.feed(b"WL", 801 + b.AGAIN_S)
    assert st.reason(802 + b.AGAIN_S, 2048 * 0.93) == "memory_near_limit"
    assert b.KILL_AFTER_S == 300  # owner's yes, 23-Dec-2026


def test_only_a_bot_silent_on_both_sides_for_5_minutes_counts_as_frozen():
    st = b.State(0, 2048)
    for t in range(5, 900, 5):
        st.feed(b"W", t)  # still starting: the event loop has not come up
    for t in range(900, 1500, 5):
        st.feed(b"", t)
    assert st.frozen_for() == 0
    st.feed(b"WL", 1500)
    for t in range(1505, 2500, 5):
        st.feed(b"L" if t % 2 else b"W", t)
        st.feed(b"L", t)  # the watchdog is stuck on a slow call, the bot is alive
    assert st.frozen_for() == 0
    st.feed(b"", 6000)  # the whole server was paused for an hour, then goes on
    assert st.frozen_for() == b.PAUSE_S < b.KILL_AFTER_S
    st.feed(b"WL", 6005)
    assert st.frozen_for() == 0
    for t in range(6010, 6301, 5):
        st.feed(b"", t)
    assert st.frozen_for() == 295 < b.KILL_AFTER_S
    st.feed(b"", 6305)
    assert st.frozen_for() == b.KILL_AFTER_S


def test_long_stacks_keep_the_bots_own_threads():
    own = 'Thread 1:\n  File "/app/main.py", line 5 in run'
    t = "\n\n".join(['Thread 9:\n  File "/usr/lib/python3/threading.py", line 1 in wait' * 5] * 200 + [own])
    assert b.short_stacks(t) == own and len(b.short_stacks("main.py/" * 9000)) == b.STACK_CHARS


def test_store_appends_and_keeps_the_newest(monkeypatch):
    monkeypatch.setenv("GITHUB_SYNC_TOKEN", "t")
    import base64
    import io
    sent = {}

    def opener(req, timeout):
        if req.get_method() == "PUT":
            sent.update(json.loads(req.data))
            return io.BytesIO(b"{}")
        rows = [{"reason": str(i)} for i in range(b.KEEP)]
        return io.BytesIO(json.dumps({"sha": "s", "content": base64.b64encode(json.dumps({"rows": rows}).encode()).decode()}).encode())
    b.store({"reason": "new"}, opener)
    rows = json.loads(base64.b64decode(sent["content"]))["rows"]
    assert len(rows) == b.KEEP and rows[-1]["reason"] == "new" and sent["sha"] == "s" and sent["branch"] == "state-sync"


BOT = textwrap.dedent("""
    import faulthandler, os, re, signal, sys, threading, time
    f = os.fdopen(int(sys.argv[1]), "wb", buffering=0)
    faulthandler.register(signal.SIGUSR1, file=f, all_threads=True, chain=False)
    def beat():
        while True:
            os.write(1, b"WL"); time.sleep(0.05)
    threading.Thread(target=beat, daemon=True).start()
    time.sleep(0.5)
    def freezes_everything():
        re.match(r"(a+)+$", "a" * 64 + "b")  # one C call that never lets another thread run
    freezes_everything()
""")


def test_a_process_where_nothing_can_run_is_explained(monkeypatch):
    monkeypatch.setattr(b, "FROZEN_S", 1.0)
    br, bw = os.pipe()
    sr, sw = os.pipe()
    p = subprocess.Popen([sys.executable, "-c", BOT, str(sw)], stdout=bw, pass_fds=(sw,))
    os.close(bw)
    os.close(sw)
    real, got = b.read_ready, []
    monkeypatch.setattr(b, "read_ready", lambda fd, wait: real(fd, min(wait, 1)))

    def save(entry):
        got.append(entry)
        os.kill(p.pid, signal.SIGKILL)
    old = signal.getsignal(signal.SIGTERM)
    try:
        assert b.main(p.pid, 2048, 7.0, br, sr, save) in ("ended", "gone")
    finally:
        signal.signal(signal.SIGTERM, old)
        p.kill()
        p.wait()
        os.close(br)
        os.close(sr)
    e = got[0]
    assert e["reason"] == "whole_process_frozen" and e["boot_ts"] == 7.0 and "freezes_everything" in e["stacks"] and e["memory_curve"]


def test_the_bot_side_starts_beats_and_never_blocks(monkeypatch):
    import main
    monkeypatch.setattr(main, "_BLACKBOX", {"proc": None, "beat_fd": None, "stack_file": None, "error": None})
    main._blackbox_beat(b"W")  # not started: nothing happens
    monkeypatch.delenv("RENDER", raising=False)
    assert main._blackbox_start() is False
    assert main._blackbox_start(force=True) is True, main._BLACKBOX["error"]
    import faulthandler
    try:
        assert main._BLACKBOX["proc"].poll() is None
        main._BLACKBOX["proc"].send_signal(signal.SIGSTOP)
        for _ in range(200_000):
            main._blackbox_beat(b"L")  # a stuck helper: the pipe fills up, the bot goes on
        main._BLACKBOX["proc"].send_signal(signal.SIGCONT)
        os.close(main._BLACKBOX["beat_fd"])
        assert main._BLACKBOX["proc"].wait(20) == 0  # the helper ends with the bot
    finally:
        faulthandler.unregister(signal.SIGUSR1)
        main._BLACKBOX["proc"].kill()


def test_restart_events_are_small_and_not_read_again_after_a_refused_write(monkeypatch):
    import main
    ev = [{"boot_ts": i, "prev_last_alarm_threads": ["x" * 80] * 8, "prev_commit": None} for i in range(300)]
    t = main._restart_events_trim(ev)
    assert len(t) == main._RESTART_EVENTS_CAP and "prev_last_alarm_threads" in t[-1] and t[0] == {"boot_ts": 200}
    monkeypatch.setattr(main, "_RESTART_STATE", {"boot_logged": False, "last_beat": 0.0, "peak_rss_now": 0.0, "last_event": None})
    reads, fail = [], [True]

    def put(k, v):
        if fail[0]:
            raise main.requests.exceptions.ConnectionError("refused")
    for i in range(5):
        with pytest.raises(Exception):
            main._restart_tracker_tick(now=1000.0 + i, get=lambda k: reads.append(k), put=put)
    fail[0] = False
    assert main._restart_tracker_tick(now=1010.0, get=lambda k: reads.append(k), put=put)["boot_ts"] == main._BOOT_TS
    assert len(reads) == 2


@pytest.mark.parametrize("first_process", [False, True])
def test_a_frozen_bot_is_ended_even_as_the_containers_first_process(monkeypatch, first_process):
    """first_process: the kernel ignores SIGKILL for it, so only the C handler that main installs can end it."""
    bot = textwrap.dedent("""
        import os, re, sys, threading, time
        os.environ.pop("RENDER", None)
        import signal, ctypes
        libc = ctypes.CDLL(None)
        libc.signal.argtypes, libc.signal.restype = [ctypes.c_int, ctypes.c_void_p], ctypes.c_void_p
        libc.signal(signal.SIGUSR2, ctypes.cast(libc._exit, ctypes.c_void_p))
        print("up", flush=True)
        re.match(r"(a+)+$", "a" * 64 + "b")
    """)
    p = subprocess.Popen([sys.executable, "-c", bot], stdout=subprocess.PIPE)
    try:
        assert p.stdout.readline() == b"up\n"
        real = os.kill
        if first_process:
            monkeypatch.setattr(b.os, "kill", lambda pid, sig: None if sig == signal.SIGKILL else real(pid, sig))
        b.end(p.pid, 0.3)
        assert p.wait(5) == (int(signal.SIGUSR2) if first_process else -signal.SIGKILL)
    finally:
        p.kill()
        p.stdout.close()


def test_main_loop_ends_a_bot_that_stays_frozen(monkeypatch):
    monkeypatch.setattr(b, "FROZEN_S", 0.5)
    monkeypatch.setattr(b, "KILL_AFTER_S", 2)
    real, saved, ended = b.read_ready, [], []
    monkeypatch.setattr(b, "read_ready", lambda fd, wait: real(fd, min(wait, 0.3)))
    monkeypatch.setattr(b, "end", ended.append)
    br, bw = os.pipe()
    sr, sw = os.pipe()
    p = subprocess.Popen([sys.executable, "-c", BOT, str(sw)], stdout=bw, pass_fds=(sw,))
    old = signal.getsignal(signal.SIGTERM)
    try:
        assert b.main(p.pid, 2048, 7.0, br, sr, saved.append) == "killed"
    finally:
        signal.signal(signal.SIGTERM, old)
        p.kill()
        p.wait()
        for fd in (br, bw, sr, sw):
            os.close(fd)
    assert ended == [p.pid] and saved[0]["reason"] == "whole_process_frozen"  # the stacks are stored before the end


def test_main_installs_the_c_handler():
    import inspect

    import main
    src = inspect.getsource(main._blackbox_start)
    assert "libc.signal(signal.SIGUSR2, ctypes.cast(libc._exit, ctypes.c_void_p))" in src
