"""User 2026-12-18 "Wire them if they cross the pfnet": the index-backtest cells with pooled PFnet > 1 (one per signal +
index, best ret/day) run on the NIFTY / SENSEX engine next to the same-as-stocks cells, each judged by View 1 on its
own per-index backtest row."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import strategy_registry as sr  # noqa: E402
import strategy_registry_index_ip as idxip  # noqa: E402
import gen_index_intraday_cells as gen  # noqa: E402

CELLS = os.path.join(ROOT, "docs", "index_intraday_cells.json")


def _cells():
    with open(CELLS) as f:
        return json.load(f)


def test_cells_file_holds_every_sweep_pick():
    with open(os.path.join(ROOT, gen.DEFAULT_SWEEP)) as f:
        picks = gen.pick(json.load(f))
    tags = {c["tag"] for c in _cells()["cells"] if not c.get("registry_name")}
    assert picks and tags == {p["tag"] for p in picks}
    for p in picks:
        assert float(p["pooled_pfnet"]) > 1.0 and p["sym"] in ("nifty", "sensex")


def test_one_leg_per_signal_and_index():
    keys = [(c["family"], c["variant"], c["sym"], c["dir"], c["tf"])
            for c in _cells()["cells"] if not c.get("registry_name")]
    assert len(keys) == len(set(keys))


def test_wired_sweep_cell_is_judged_on_its_own_per_index_row():
    reg = {s.name: s for s in sr.REGISTRY}
    for c in _cells()["cells"]:
        if c.get("registry_name"):
            continue
        row = reg[c["tag"]]
        assert row.source == idxip.SWEEP_SOURCE
        assert row.metrics.universe == "nse_index_" + c["sym"]  # per-index numbers, not the pooled win-less row
        assert row.notes.startswith("Wired")


def test_unwired_sweep_rows_are_evidence_only():
    wired = {c["tag"] for c in _cells()["cells"] if not c.get("registry_name")}
    rows = [s for s in sr.REGISTRY if s.source == idxip.SWEEP_SOURCE]
    assert len(rows) == 1042
    for s in rows:
        assert s.entry_fn is None
        assert s.notes.startswith("Wired") == (s.name in wired)
