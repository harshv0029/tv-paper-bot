"""B-2059 (watchdog 18-Dec 15:27 IST, loop lag 17.4 s inside /strategy-viable-stack's live-gate summary): the summary
is cached 60 s (rebuilt at once when the active definition or the switches change), and the slot loop resolves each
rejected tag once instead of once per slot."""
from contextlib import closing
from unittest.mock import patch

import main


def test_summary_is_cached_then_rebuilt_after_ttl():
    main._LIVE_GATE_CACHE.update({"ts": 0.0, "out": None, "key": None})
    with closing(main.get_db()) as c, patch.object(main, "_live_entry_gate_summary_build",
                                                  side_effect=lambda conn: {"n": object()}) as b:
        first = main._live_entry_gate_summary(c)
        assert main._live_entry_gate_summary(c) is first and b.call_count == 1
        main._LIVE_GATE_CACHE["ts"] -= main.LIVE_GATE_CACHE_SECONDS + 1
        assert main._live_entry_gate_summary(c) is not first and b.call_count == 2


def test_switch_change_rebuilds_at_once():
    main._LIVE_GATE_CACHE.update({"ts": 0.0, "out": None, "key": None})
    with closing(main.get_db()) as c, patch.object(main, "_live_entry_gate_summary_build",
                                                  side_effect=lambda conn: {"n": object()}) as b:
        with patch.object(main, "is_trading_enabled", return_value=True):
            main._live_entry_gate_summary(c)
        with patch.object(main, "is_trading_enabled", return_value=False):
            main._live_entry_gate_summary(c)
        assert b.call_count == 2


def test_slot_loop_resolves_each_tag_once():
    rej = {"by_strategy": [{"strategy": "t1", "count": 2}, {"strategy": "t1", "count": 1}, {"strategy": "t2", "count": 1}]}
    slots = [{"name": f"s{i}", "enabled": True, "criteria": None, "names": ["r1"]} for i in range(5)]
    with closing(main.get_db()) as c, \
         patch.object(main, "_stack_slots", return_value=slots), patch.object(main, "_slots_admit_map", return_value={}), \
         patch.object(main, "_slot_names", return_value=["r1"]), \
         patch.dict(main._STRATEGY_TAG_TO_REGISTRY_NAME, {"t1": "r1", "t2": "r2"}), \
         patch.object(main, "_registry_entry", return_value=None) as reg:
        c.execute("CREATE TABLE IF NOT EXISTS strategy_viable_stack (id INTEGER PRIMARY KEY, created_at REAL, label TEXT, names TEXT)")
        c.execute("INSERT INTO strategy_viable_stack (created_at, label, names) VALUES (1, 'x', '[]')")
        out = main._viability_slots_summary(c, rej)
    assert reg.call_count == 2  # once per distinct tag, not 3 rows x 5 slots
    assert all(o["rejects_today"] == 1 and o["rejects_by_factor"] == {"not_in_list": 1} for o in out)
