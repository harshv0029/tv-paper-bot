"""The stored-data replays of 23-Dec-2026: one registry row per rule, direction and candle, true to the full table, none wired for real."""
import csv
import gzip
import json
import re

import strategy_registry as sr
import strategy_registry_b2168 as b

import main

GRAMMAR = re.compile(r"^[a-z0-9]+(_[a-z0-9]+)*__[a-z0-9_]+__(long|short)__(1w|1d|4h|1h|15m|5m|1m)__[a-z0-9_]+__v\d+$")
ROWS = {s.name: s for s in sr.REGISTRY if s.source in set(b.SOURCES.values())}


def test_rows_match_the_full_table():
    names = set()
    for (best_file, cells_file), least in zip(b.DAYS.values(), ((50000, 800), (5000, 80))):
        with gzip.open(cells_file, "rt") as f:
            cells = {r["tag"]: r for r in csv.DictReader(f)}
        best = json.load(open(best_file))["rows"]
        assert len(cells) > least[0] and len(best) > least[1] and {r[0] for r in best} <= cells.keys()
        names |= {r[0] for r in best}
        for r in best:
            c = cells[r[0]]
            assert (int(c["n"]), c["pfnet"]) == (r[2], "" if r[3] is None else str(r[3]))
    assert names == set(ROWS)


def test_the_best_cell_is_not_sold_as_the_rule():
    for s in ROWS.values():
        assert "median PFnet of its cells" in s.notes and "in both periods" in s.notes
    assert set(b.KEEP) <= ROWS.keys()


def test_grammar_and_no_real_entry():
    assert all(GRAMMAR.match(n) for n in ROWS), [n for n in ROWS if not GRAMMAR.match(n)][:3]
    assert not ROWS.keys() & set(main._STRATEGY_TAG_TO_REGISTRY_NAME.values())
    assert all(s.entry_fn is None for s in ROWS.values())
    assert not any(n.startswith(("baseline__", "control__")) for n in ROWS)
