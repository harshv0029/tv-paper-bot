"""B-2173: the scheduler tick must run the bonus/split pass. It was called through _real_off_loop, which passes a DB
connection as the first argument; _corporate_actions_daily takes `now` there, so every tick raised AttributeError."""
import ast
import inspect
import os

import main

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py")


def _off_loop_targets():
    for node in ast.walk(ast.parse(open(SRC, encoding="utf-8").read())):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_real_off_loop" and node.args:
            if isinstance(node.args[0], ast.Name):
                yield node.args[0].id


def test_every_real_off_loop_target_takes_a_conn_first():
    names = set(_off_loop_targets())
    assert len(names) > 5
    bad = []
    for n in names:
        fn = getattr(main, n, None)
        if fn is None:
            continue
        params = list(inspect.signature(fn).parameters)
        if not params or "conn" not in params[0]:
            bad.append((n, params[:1]))
    assert not bad, f"called with a DB connection but the first parameter is not conn: {bad}"


def test_tick_still_runs_the_corporate_action_pass():
    src = inspect.getsource(main._scheduler_tick)
    assert "asyncio.to_thread(_corporate_actions_daily)" in src
    assert src.index("_corporate_actions_daily") < src.index("_market_open_event_check")
