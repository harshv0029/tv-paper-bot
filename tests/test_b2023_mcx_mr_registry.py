"""B-2023: the 12 MCX cells wired 2026-12-15 get their own `_mr` replay rows (run 49580835513) with win % and hold hours,
pass or fail; the 8 B-1270 rows stay; the 3 cells below PFnet 1.0 stay unwired."""
import json
import os

import strategy_registry as sr
import strategy_registry_mcx_mr as m
from strategy_registry_main_replay import mr_name

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_NEW = json.load(open(os.path.join(_ROOT, "docs", "backtest_data", "mcx_live_replay_run_49580835513.json")))["rows"]


def _row(tag):
    return next((x for x in sr.REGISTRY if x.name == mr_name(tag)), None)


def test_all_12_new_rows_registered_with_hold_and_win():
    assert len(_NEW) == 12
    for r in _NEW:
        x = _row(r["tag"])
        assert x is not None, r["tag"]
        assert x.metrics.pfnet == r["pfnet"] and x.metrics.n_trades == r["n"]
        assert x.metrics.avg_held_hrs == round(r["avg_held_days"] * 6.25, 2)
        assert x.metrics.win_rate_pct == r["win_pct"]
        assert "49580835513" in x.metrics.run_ref


def test_old_b1270_rows_still_registered_once():
    names = [x.name for x in sr.REGISTRY]
    old = json.load(open(os.path.join(_ROOT, "docs", "backtest_data", "mcx_live_replay_run_38582151119.json")))["rows"]
    for r in old:
        assert names.count(mr_name(r["tag"])) == 1


def test_below_floor_cells_stay_unwired():
    import main
    wired = {c[0] for c in main._MCX_DAILY_CELLS}
    for r in _NEW:
        assert (r["tag"] in wired) == (r["pfnet"] >= sr.PFNET_LIVE_FLOOR), r["tag"]
        assert main._STRATEGY_TAG_TO_REGISTRY_NAME.get(r["tag"], mr_name(r["tag"])) == mr_name(r["tag"]) or r["tag"] not in wired


def test_runs_listed_newest_first_and_missing_file_is_safe(monkeypatch):
    assert m._RUNS[0] == "49580835513"
    monkeypatch.setattr(m, "_RUNS", ("does_not_exist",))
    assert m.build() == []
