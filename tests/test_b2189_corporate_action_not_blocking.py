"""B-2189: the bonus/split pass (one source lookup per held symbol) held the scheduler tick for 1,231 s on 23-Dec-2026."""
import inspect
import sqlite3
import threading
import time

import main


def _reset(monkeypatch, fn):
    monkeypatch.setattr(main, "_ca_pass_thread", None)
    monkeypatch.setattr(main, "_corporate_actions_daily", fn)


def test_a_slow_pass_does_not_hold_the_tick_and_runs_once(monkeypatch):
    go, calls = threading.Event(), []
    _reset(monkeypatch, lambda: (calls.append(1), go.wait(10)))
    t0 = time.time()
    assert main._corporate_actions_step(wait_s=.1) is False
    assert main._corporate_actions_step(wait_s=5) is False  # the same pass is still running: no second one, no second wait
    assert time.time() - t0 < 2 and calls == [1]
    go.set()
    main._ca_pass_thread.join(5)
    assert main._corporate_actions_step(wait_s=5) is True and calls == [1, 1]


def test_a_quick_pass_is_done_before_the_tick_reads_a_stop(monkeypatch):
    done = []
    _reset(monkeypatch, lambda: done.append(1))
    assert main._corporate_actions_step(wait_s=5) is True and done == [1]


def test_a_failing_pass_never_raises(monkeypatch, capsys):
    def boom():
        raise RuntimeError("x")
    _reset(monkeypatch, boom)
    assert main._corporate_actions_step(wait_s=5) is True
    assert "corporate-action pass failed" in capsys.readouterr().out


def test_real_holdings_are_looked_up_first(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE real_positions_swing (symbol TEXT, day TEXT, qty INT)")
    conn.execute("INSERT INTO real_positions_swing VALUES ('ZYDUSLIFE.NS', '2026-12-10', 1)")
    monkeypatch.setattr(main, "_ca_held_symbols", lambda c: {s: "2026-12-10" for s in ("AAA", "ZYDUSLIFE", "BBB")})
    seen = []
    main._apply_corporate_actions(conn, fetch=lambda b, a, z: seen.append(b) or {"checked": True, "events": []})
    assert seen == ["ZYDUSLIFE", "AAA", "BBB"]


def test_open_protect_does_not_wait_for_the_lookup():
    src = inspect.getsource(main._open_protect_prearm)
    assert "_corporate_actions_step(wait_s=3)" in src and "_corporate_actions_daily()" not in src
