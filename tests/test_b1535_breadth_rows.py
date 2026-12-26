"""B-1535: every cell of the 12-year breadth run is registered with its raw figures, none can trade."""
import json
import os

import main
import strategy_registry as sr
import strategy_registry_c20261223 as c

FILE = os.path.join(c._DIR, "b1535_breadth_lab_12y_20261223.json")


def test_every_cell_is_registered_raw_and_unwired():
    cells = json.load(open(FILE))["results"]
    mine = {s.name: s for s in sr.REGISTRY if s.source == c.SOURCES["breadth"]}
    assert len(mine) == len(cells) == 263
    wired = set(main._STRATEGY_TAG_TO_REGISTRY_NAME.values())
    for tag, r in cells.items():
        s = mine.get(tag) or mine[tag[:-1] + "2"]
        assert (s.metrics.pfnet, s.metrics.n_trades, s.metrics.win_rate_pct) == (r["pfnet"], r["n"], r["win_pct"]), tag
        assert s.entry_fn is None and s.name not in wired
