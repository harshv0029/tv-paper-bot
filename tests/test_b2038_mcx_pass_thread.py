"""B-2038: the MCX intraday pass runs on its own thread, waits for scans (capped), is tracked in stage_rss, skips
cells that cannot be evaluated, and real option BUYs are serialised across threads."""
import threading
import time

import pytest

import main
import mcx_intraday as mi


@pytest.fixture
def tick_env(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "b2038.db"))
    main.init_db()
    calls = []
    monkeypatch.setattr(main, "_mcx_ip_table_ready", lambda: True)
    monkeypatch.setattr(main, "_mcx_ip_step", lambda conn, now=None: calls.append(now))
    monkeypatch.setattr(main, "_mcx_ip_last_pass_ts", 0.0)
    monkeypatch.setattr(main, "ist_now", lambda: main.dt.datetime(2026, 12, 17, 12, 0, tzinfo=main.IST)
                        if hasattr(main, "IST") else main.dt.datetime(2026, 12, 17, 12, 0))
    main._MCX_IP_DEFER["since"] = 0.0
    main._PREFETCH_ACTIVE["n"] = 0
    main._STAGE_ACTIVE.clear()
    yield calls
    main._PREFETCH_ACTIVE["n"] = 0
    main._STAGE_ACTIVE.clear()
    main._MCX_IP_DEFER["since"] = 0.0


def _tick():
    with main.closing(main.get_db()) as c:
        main._mcx_ip_tick(c)


def test_pass_runs_and_is_tracked_in_stage_rss(tick_env):
    main._STAGE_RSS.pop("mcx_ip_pass", None)
    _tick()
    assert len(tick_env) == 1
    assert main._STAGE_RSS["mcx_ip_pass"]["runs"] == 1
    assert main._MCX_IP_HEALTH["pass_seconds"] is not None


def test_pass_waits_while_a_scan_runs_then_runs_after_cap(tick_env, monkeypatch):
    main._STAGE_ACTIVE["swing_prefetch"] = 1
    _tick()
    assert tick_env == []  # deferred
    assert main._MCX_IP_DEFER["since"] > 0
    main._MCX_IP_DEFER["since"] = time.time() - main.MCX_IP_DEFER_MAX_S - 1
    _tick()
    assert len(tick_env) == 1  # cap reached: runs even though the scan is still going
    assert main._MCX_IP_DEFER["since"] == 0.0


def test_pass_runs_as_soon_as_scan_ends(tick_env):
    main._PREFETCH_ACTIVE["n"] = 1
    _tick()
    assert tick_env == []
    main._PREFETCH_ACTIVE["n"] = 0
    _tick()
    assert len(tick_env) == 1


def test_own_stage_does_not_count_as_busy(tick_env):
    main._STAGE_ACTIVE["mcx_ip_pass"] = 1
    assert main._mcx_ip_scan_busy() is False


def test_not_on_the_fo_tick_thread_and_loop_never_raises(monkeypatch):
    assert "_mcx_ip_tick" not in main._fo_tick_steps.__code__.co_names
    monkeypatch.setattr(main, "_mcx_ip_tick", lambda c: (_ for _ in ()).throw(RuntimeError("boom")))
    slept = []
    main._mcx_ip_loop(sleep=slept.append, rounds=2)
    assert slept == [main.MCX_IP_LOOP_SLEEP_S] * 2


def _cell(tag="t1"):
    return {"tag": tag, "family": "fam", "variant": "var", "symbol": "GC=F", "tf": "1h", "dir": "long"}


def test_cell_failing_three_times_is_skipped_logged_once(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "b.db"))
    main.init_db()
    main._MCX_IP_HEALTH["broken_cells"].clear()
    main._MCX_IP_FAILS.clear()
    main._MCX_IP_SEEN.clear()
    monkeypatch.setattr(mi, "load_cells", lambda path=None: [_cell()])
    monkeypatch.setattr(main, "_MCX_IP_SPECS", {("fam", "var"): None})
    import pandas as pd
    df = pd.DataFrame({"Open": [1.0] * 5, "High": [1.0] * 5, "Low": [1.0] * 5, "Close": [1.0] * 5, "Volume": [1.0] * 5},
                      index=pd.date_range("2026-12-17 09:00", periods=5, freq="1h"))
    monkeypatch.setattr(main, "_mcx_ip_frame", lambda sym, tf: df)
    monkeypatch.setattr(main, "_mcx_ip_completed", lambda full, tf, now: full)
    monkeypatch.setattr(mi.sweep(), "MIN_BARS", 1)
    monkeypatch.setattr(mi, "evaluate", lambda specs, c, comp: (_ for _ in ()).throw(KeyError("Date")))
    main._MCX_IP_FRAME_CACHE.clear()
    for i in range(5):
        with main.closing(main.get_db()) as c:
            main._mcx_ip_step(c, frames={})
    assert "t1" in main._MCX_IP_HEALTH["broken_cells"]
    assert main._MCX_IP_FAILS["t1"] == 3
    main._MCX_IP_HEALTH["broken_cells"].clear()
    main._MCX_IP_FAILS.clear()


def test_unknown_family_skipped_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "c.db"))
    main.init_db()
    main._MCX_IP_HEALTH["broken_cells"].clear()
    monkeypatch.setattr(mi, "load_cells", lambda path=None: [_cell("t2")])
    monkeypatch.setattr(main, "_MCX_IP_SPECS", {("other", "x"): None})
    monkeypatch.setattr(main, "_mcx_ip_frame", lambda sym, tf: pytest.fail("must not fetch for a broken cell"))
    with main.closing(main.get_db()) as c:
        main._mcx_ip_step(c, frames={})
    assert "not in main.py" in main._MCX_IP_HEALTH["broken_cells"]["t2"]
    main._MCX_IP_HEALTH["broken_cells"].clear()


def test_cell_with_open_trade_never_marked_broken(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "d.db"))
    main.init_db()
    main._MCX_IP_HEALTH["broken_cells"].clear()
    with main.closing(main.get_db()) as c:
        cols = [r[1] for r in c.execute(f"PRAGMA table_info({main._MCX_IP_TABLE})") if r[3] and r[4] is None and not r[5]]
        vals = {k: "x" for k in cols}
        vals.update(tag="t3", status="open", sig_bar_ts="x")
        c.execute(f"INSERT INTO {main._MCX_IP_TABLE} ({', '.join(vals)}) VALUES ({', '.join('?' * len(vals))})",
                  list(vals.values()))
        c.commit()
        assert main._mcx_ip_mark_broken(c, "t3", "boom") is False
    assert "t3" not in main._MCX_IP_HEALTH["broken_cells"]


def test_real_option_buys_serialised_across_threads(monkeypatch):
    active, peak = [0], [0]

    def slow(*a, **k):
        active[0] += 1
        peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        active[0] -= 1
        return "ok"
    monkeypatch.setattr(main, "_real_fo_buy_contract_unlocked", slow)
    ts = [threading.Thread(target=main._real_fo_buy_contract, args=(None, "k", "X", {}, "t", "c", "r")) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert peak[0] == 1
