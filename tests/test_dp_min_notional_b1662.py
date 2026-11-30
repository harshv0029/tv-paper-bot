"""B-1662 (user 2026-12-01 "Do it now"): a delivery (CNC) swing entry must be >= Rs4,720 so the flat Rs23.60 DP
charge stays <= 0.5%. Applies to every strategy (no metrics / override / no pfgross included). Real-money gate.
Run: pytest tests/test_dp_min_notional_b1662.py"""
import inspect

import main


def test_floor_value():
    assert main.DP_MIN_NOTIONAL_INR == 4720.0


def test_30nov_entries_blocked_and_big_allowed():
    for qty, px in ((1, 358.0), (1, 939.0), (1, 246.0), (2, 97.0), (9, 186.0)):  # NYKAA INDIANB VEDL MAHABANK GAIL
        assert main._dp_min_notional_block(qty, px), (qty, px)
    assert main._dp_min_notional_block(5, 944.0) is None  # Rs4,720 exactly passes
    assert main._dp_min_notional_block(10, 1000.0) is None
    assert main._dp_min_notional_block(0, 100.0) is None and main._dp_min_notional_block(None, 1) is None
    assert "0.50%" not in main._dp_min_notional_block(1, 4000.0) and "max 0.5%" in main._dp_min_notional_block(1, 4000.0)


def test_wired_before_the_pfnet_gate_and_flagged_viability():
    src = inspect.getsource(main._maybe_place_real_swing_entry)
    assert "_dp_min_notional_block(qty, ltp)" in src and '"skipped_dp_min_notional"' in src
    assert src.index("_dp_min_notional_block(qty, ltp)") < src.index("_dp_charge_verdict(strategy, qty, ltp)")
    assert src.index("_dp_min_notional_block(qty, ltp)") < src.index("place_real_entry(")
    assert main._entry_reject_flag("skipped_dp_min_notional") == "viability"
