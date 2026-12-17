"""B-2042: MCX cells carry the sweep's pooled hold so the View 1 max-hold slots can judge them; /fo-entry-diagnosis
reads a past IST day's attempts with ?day=."""
import json
import os
import subprocess
import sys
import tempfile
from contextlib import closing

import strategy_registry_mcx_ip as rmi

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _cells_file(d, tags):
    p = os.path.join(d, "cells.json")
    json.dump({"cells": [{"tag": t, "tf": "4h", "category": "buy", "pooled_pfnet": 1.5, "pooled_n": 40, "exit": "base",
                          "atr_k": 1.0} for t in tags]}, open(p, "w"))
    return p


def test_registry_reads_pooled_hold_and_fails_closed_without_it(monkeypatch):
    d = tempfile.mkdtemp()
    monkeypatch.setattr(rmi, "_CELLS", _cells_file(d, ["zz_b2042_a__x__long__4h__p__v1", "zz_b2042_b__x__long__4h__p__v1"]))
    hp = os.path.join(d, "holds.json")
    json.dump({"holds": {"zz_b2042_a__x__long__4h__p__v1": {"pooled_avg_held_hrs": 31.5}}}, open(hp, "w"))
    monkeypatch.setattr(rmi, "_HOLDS", hp)
    got = {s.name: s.metrics.avg_held_hrs for s in rmi.build()}
    assert got == {"zz_b2042_a__x__long__4h__p__v1": 31.5, "zz_b2042_b__x__long__4h__p__v1": None}
    monkeypatch.setattr(rmi, "_HOLDS", os.path.join(d, "missing.json"))
    assert all(s.metrics.avg_held_hrs is None for s in rmi.build())


def test_cell_holds_script_pools_by_n_across_symbols():
    d = tempfile.mkdtemp()
    json.dump({"cells": {"a": {"pooled_key": "k", "avg_held_hrs": 10, "n": 2},
                         "b": {"pooled_key": "k", "avg_held_hrs": 40, "n": 1},
                         "c": {"pooled_key": "other", "avg_held_hrs": 99, "n": 5}}}, open(os.path.join(d, "r.json"), "w"))
    json.dump({"cells": [{"tag": "a"}, {"tag": "gone"}]}, open(os.path.join(d, "c.json"), "w"))
    out = os.path.join(d, "o.json")
    subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "mcx_cell_holds.py"), os.path.join(d, "r.json"),
                    os.path.join(d, "c.json"), out], check=True, capture_output=True)
    o = json.load(open(out))
    assert o["holds"]["a"]["pooled_avg_held_hrs"] == 20.0 and o["holds"]["a"]["pooled_n"] == 3
    assert o["missing"] == ["gone"]


def test_fo_entry_diagnosis_day_param_reads_that_day():
    import main
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    main.DB_PATH = path
    main.init_db()
    with closing(main.get_db()) as conn:
        conn.execute("INSERT INTO real_fo_trades (ts, day, leg_key, side, status, detail) VALUES (?, ?, ?, 'B', ?, ?)",
                     (1797515000.0, "2026-12-17", "GOLDM:CALL", "skipped_strategy_not_viable", "strategy_tag=x"))
        conn.commit()
    r = main.fo_entry_diagnosis(day="2026-12-17")
    assert r["attempts_day_ist"] == "2026-12-17"
    assert [a["leg"] for a in r["attempts_today"]] == ["GOLDM:CALL"]
    assert r["skipped_reasons_today"] == {"skipped_strategy_not_viable": 1}
    bad = main.fo_entry_diagnosis(day="2026-12-17; drop")
    assert bad["attempts_day_ist"] == main.ist_now().strftime("%Y-%m-%d")
