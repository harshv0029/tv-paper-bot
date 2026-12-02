"""B-1810 stage 2: View 6's hook is launched by its own 30 s loop as well as the tick, through one shared launcher
(never two passes at once), honouring the send lease."""
import asyncio
import inspect

import main


def test_launcher_one_pass_at_a_time(monkeypatch):
    calls = []
    gate = {"go": False}

    def hook():
        calls.append(1)
        import time
        while not gate["go"]:
            time.sleep(0.01)
    monkeypatch.setattr(main, "_fno_momo_tick_hook", hook)
    monkeypatch.setattr(main, "_fno_momo_task", None)

    async def run():
        assert main._fno_momo_launch() is True
        await asyncio.sleep(0.05)
        assert main._fno_momo_launch() is False  # still running
        gate["go"] = True
        await main._fno_momo_task
        assert main._fno_momo_launch() is True
        await main._fno_momo_task
    asyncio.run(run())
    assert len(calls) == 2


def test_loop_launches_without_tick_and_respects_lease(monkeypatch):
    launched, standby = [], {"v": True}
    monkeypatch.setattr(main, "FNO_MOMO_OWN_LOOP_S", 0.01)
    monkeypatch.setattr(main, "_lease_standby_now", lambda: standby["v"])
    monkeypatch.setattr(main, "_fno_momo_launch", lambda: launched.append(1) or True)

    async def run():
        t = asyncio.create_task(main._fno_momo_loop())
        await asyncio.sleep(0.1)
        assert launched == []  # standby instance never launches
        standby["v"] = False
        await asyncio.sleep(0.1)
        t.cancel()
    asyncio.run(run())
    assert launched


def test_wired_at_startup_and_tick_uses_shared_launcher():
    assert "_fno_momo_loop()" in inspect.getsource(main._start_scheduler)
    src = inspect.getsource(main._scheduler_tick)
    assert "_fno_momo_launch()" in src and "asyncio.to_thread(_fno_momo_tick_hook)" not in src
