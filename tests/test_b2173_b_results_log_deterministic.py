"""B-1745: the results log must not depend on process-wide viability settings (plain run = render inside pytest)."""
import sys
from pathlib import Path

import strategy_registry as sr

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import gen_strategy_results_log as g  # noqa: E402

LIVE_COSTS = {"equity_intraday": 0.10, "equity_swing": 0.35}  # the values of a plain (non-pytest) run


def _subset():
    """Rows whose verdict really flips between the live product costs and the base cost, plus a few that do not."""
    rows = [s for s in sr.REGISTRY if s.metrics and s.metrics.pfnet is not None and 0.9 < s.metrics.pfnet < 1.0][:3000]
    return rows


def test_render_same_under_live_costs_and_active_stack(monkeypatch):
    rows = _subset()
    monkeypatch.setattr(sr, "REGISTRY", rows)
    base = g.render(), g.render_gt1()
    monkeypatch.setattr(sr, "PRODUCT_COST_PCT", dict(LIVE_COSTS))
    assert any(s.is_viable() for s in rows), "no row flips: the test would prove nothing"
    assert (g.render(), g.render_gt1()) == base
    monkeypatch.setattr(sr, "VIABLE_STACK_ACTIVE", True)
    monkeypatch.setattr(sr, "VIABLE_OVERRIDES", {rows[0].name})
    assert (g.render(), g.render_gt1()) == base
    assert sr.PRODUCT_COST_PCT == LIVE_COSTS and sr.VIABLE_STACK_ACTIVE is True, "settings must be restored"
