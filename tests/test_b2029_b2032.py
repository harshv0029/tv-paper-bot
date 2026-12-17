"""B-2029 (stop re-anchor on a gap toward the stop), B-2030/B-2031 (per-step scan timings), B-2032 (Kotak 5203)."""
import datetime as dt
import inspect

import main


# ---- B-2029 ----
def test_long_gap_down_keeps_signal_pct_distance():
    # IDFCFIRSTB 2026-12-16: signal 82.20, stop 80.91 (1.57%), opened 81.42
    sl, note = main._reanchor_stop_to_live(82.20, 80.91, 81.42)
    assert sl == round(81.42 * (1 - (82.20 - 80.91) / 82.20), 2) and sl < 80.91 and note.startswith("B-2029")
    assert abs((81.42 - sl) / 81.42 - (82.20 - 80.91) / 82.20) < 1e-3


def test_long_never_tightens_or_moves_when_price_is_above_signal():
    assert main._reanchor_stop_to_live(82.20, 80.91, 82.80) == (80.91, None)
    assert main._reanchor_stop_to_live(82.20, 80.91, 82.20) == (80.91, None)


def test_short_gap_up_widens_above():
    sl, note = main._reanchor_stop_to_live(100.0, 102.0, 101.0, short=True)
    assert sl == 103.02 and note
    assert main._reanchor_stop_to_live(100.0, 102.0, 99.0, short=True) == (102.0, None)


def test_bad_inputs_pass_through():
    assert main._reanchor_stop_to_live(0, 80.0, 81.0) == (80.0, None)
    assert main._reanchor_stop_to_live(82.0, None, 81.0) == (None, None)
    assert main._reanchor_stop_to_live("x", 80.0, 81.0) == (80.0, None)


def test_wired_into_both_swing_entries_before_sizing():
    for fn, short in ((main._maybe_place_real_swing_entry, False), (main._maybe_place_real_swing_short_entry, True)):
        src = inspect.getsource(fn)
        i = src.index("_reanchor_stop_to_live(")
        assert i < src.index("_real_swing_qty_by_risk(") and ("short=True" in src[i:i + 120]) == short


# ---- B-2030 / B-2031 ----
def test_steps_ride_on_rows_and_step_max(monkeypatch):
    monkeypatch.setattr(main, "_SCAN_SLA", {"day": None, "engines": {}})
    now = dt.datetime(2026, 12, 16, 10, 0)
    main._scan_sla_record("view6_view7_fno_pass", 90, now=now, steps={"snapshot": 5.04, "view7_multileg": 70})
    main._scan_sla_record("view6_view7_fno_pass", 30, now=now, steps={"snapshot": 9, "view7_multileg": 10})
    e = main.scan_sla()["engines"]["view6_view7_fno_pass"]
    assert e["worst"][0]["steps"] == {"snapshot": 5.0, "view7_multileg": 70.0}
    assert e["step_max_s"] == {"snapshot": 9.0, "view7_multileg": 70.0}


def test_hooks_pass_steps():
    assert "steps=_steps" in inspect.getsource(main._fno_momo_tick_hook)
    for k in ("snapshot", "eod_sweep", "v6_real_sweep", "momo_variants", "idxopt", "view7_multileg", "view8_9_fut"):
        assert f'_lap("{k}")' in inspect.getsource(main._fno_momo_tick_hook)
    assert '"prefetch_s", "scan_s", "tick_wait_s"' in inspect.getsource(main._bar_sweep_loop)
    assert 'stats["slowest"]' in inspect.getsource(main._bar_sweep_once) or "slowest" in inspect.getsource(
        main._bar_sweep_scan)


# ---- B-2032 ----
class _K:
    def __init__(self, h):
        self._h = h

    def holdings(self):
        if isinstance(self._h, Exception):
            raise self._h
        return self._h


def test_no_data_reply_detection():
    assert main._positions_no_data_reply({"stCode": 5203, "errMsg": "No Data"})
    assert main._positions_no_data_reply({"emsg": "No Data", "stat": "Not_Ok"})
    assert not main._positions_no_data_reply({"error": "timeout", "stCode": 5203})
    assert not main._positions_no_data_reply({"data": []})
    assert not main._positions_no_data_reply({"stCode": 900, "errMsg": "Invalid session"})
    assert not main._positions_no_data_reply(None)


def test_holdings_proof_required():
    assert main._holdings_call_ok(_K({"data": []}))
    assert not main._holdings_call_ok(_K({"error": "x"}))
    assert not main._holdings_call_ok(_K({"stCode": 5203}))
    assert not main._holdings_call_ok(_K(RuntimeError("down")))


def test_reconcile_core_uses_both_checks():
    src = inspect.getsource(main._reconcile_real_positions_core)
    assert "_positions_no_data_reply(positions_resp) and _holdings_call_ok(kotak_neo)" in src
    assert src.index("_holdings_call_ok(kotak_neo)") < src.index("returned no data list (B-1979)")
