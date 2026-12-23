"""B-2184: the paper archive never goes back from closed to open; its rule is the one main.py uses on restore."""
import importlib.util
import itertools

import main

_s = importlib.util.spec_from_file_location("mpa", "scripts/merge_paper_archive.py")
mpa = importlib.util.module_from_spec(_s)
_s.loader.exec_module(mpa)
F = ["tag", "opened_ts", "symbol"]


def _r(status="open", **k):
    return {"tag": "t", "symbol": "ASHOKLEY.NS", "opened_ts": 100.0, "status": status, "last_ts": 150.0, **k}


def test_a_server_row_left_open_by_a_restart_never_reopens_a_closed_trade():
    closed = _r("closed", close_ts=200.0, pnl_pct=1.2)
    assert mpa.merge([closed], [_r(last_ts=999.0)], F) == [closed]
    assert mpa.merge([_r()], [closed], F) == [closed]  # the normal way forward still works


def test_equal_rank_keeps_the_server_copy_and_a_later_tick_wins():
    assert mpa.merge([_r(note="git")], [_r(note="server")], F)[0]["note"] == "server"
    assert mpa.merge([_r(last_ts=300.0)], [_r(last_ts=150.0)], F)[0]["last_ts"] == 300.0


def test_real_closed_trades_move_forward_only():
    f = ["src_table"]
    a, b = {"src_table": "x", "status": "resolved", "resolved_ts": 5}, {"src_table": "x", "status": "unpriced", "resolved_ts": 9}
    assert mpa.merge([a], [b], f) == [a] and mpa.merge([b], [a], f) == [a]


def test_copies_inside_git_keep_the_most_advanced():
    closed = _r("closed", close_ts=200.0)
    assert mpa.merge([_r(), closed], [], F) == [closed]


def test_same_answer_as_main():
    rows = [_r(s, opened_ts=o, close_ts=c, last_ts=l) for s, o, c, l in itertools.product(
        ("open", "closed", "unpriced", "resolved"), (0, 100.0, 105.0), (None, 7.0), (None, 3.0))]
    assert all(mpa._better(x, y) == main._paper_archive_better(x, y) for x in rows for y in rows)
