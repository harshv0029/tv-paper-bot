"""Stored-data runs of 23-Dec-2026: registered once, with their numbers, and wired nowhere."""
import json

import strategy_registry as sr
import strategy_registry_b2186 as b

import main


def test_rows_registered_once_and_not_wired():
    want = {r[0]: r for f in reversed(b.FILES) for run in json.load(open(f))["runs"] for r in run["rows"] if r[2] is not None}
    rows = [s for s in sr.REGISTRY if s.source == b.SOURCE]
    names = [s.name for s in sr.REGISTRY]
    assert len(rows) > 1400 and len(set(names)) == len(names)
    assert all(s.name in want and s.metrics.pfnet == want[s.name][2] and s.metrics.n_trades == want[s.name][1] for s in rows)
    assert not {s.name for s in rows} & set(main._STRATEGY_TAG_TO_REGISTRY_NAME.values())
