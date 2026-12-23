"""B-2045: the close-5 safety net runs on its own thread, so a slow scheduler tick cannot skip it, and never twice at once."""
import inspect
import threading

import pytest

import main


def test_the_net_runs_from_its_own_loop_inside_the_window_only(monkeypatch):
    ran, slept, open_ = [], [], iter([True, False])
    monkeypatch.setattr(main, "_b2045_in_window", lambda now=None: next(open_))
    monkeypatch.setattr(main, "_b2045_safety_net", lambda conn, now=None: ran.append(1))
    main._b2045_net_loop(sleep=slept.append, rounds=2)
    assert ran == [1] and slept == [main.B2045_LOOP_S] * 2 and main.B2045_LOOP_S * 4 < main.B2045_BEFORE_CLOSE_MIN * 60


def test_an_error_does_not_stop_the_loop(monkeypatch):
    n = []
    monkeypatch.setattr(main, "_b2045_in_window", lambda now=None: n.append(1) or 1 / 0)
    main._b2045_net_loop(sleep=lambda s: None, rounds=3)
    assert len(n) == 3


def test_two_passes_never_overlap(monkeypatch):
    inside, go, calls = threading.Event(), threading.Event(), []

    def slow(conn, now=None):
        calls.append(1)
        inside.set()
        go.wait(5)
        return {"ran": True}
    monkeypatch.setattr(main, "_b2045_pass", slow)
    t = threading.Thread(target=main._b2045_safety_net, args=(None,))
    t.start()
    assert inside.wait(5)
    assert main._b2045_safety_net(None)["ran"] is False
    go.set()
    t.join(5)
    assert calls == [1] and main._b2045_safety_net(None)["ran"] is True


def test_the_lock_is_released_after_an_error(monkeypatch):
    monkeypatch.setattr(main, "_b2045_pass", lambda conn, now=None: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        main._b2045_safety_net(None)
    assert main._b2045_net_lock.acquire(blocking=False)
    main._b2045_net_lock.release()


def test_the_thread_is_started_with_the_app():
    assert "target=_b2045_net_loop" in inspect.getsource(main)


def test_every_single_leg_tag_an_engine_opens_is_seen_by_the_same_day_exit():
    """A new real option engine must use a tag the 30 s same-day pass selects."""
    src = inspect.getsource(main._maybe_sync_real_fo_option_stop_losses)
    assert "single_leg_%" in src and "strike_setup_%" in src
    for p in (main.MCX_IP_REAL_PREFIX, main.IDX_IP_REAL_PREFIX, main.FNO_V6_REAL_TAG_PREFIX):
        assert p.startswith("single_leg_")
