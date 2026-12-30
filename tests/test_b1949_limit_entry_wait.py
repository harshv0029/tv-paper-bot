"""B-1949 (user 2026-12-09): a swing / swing-short entry whose live price ran away > the 2% tolerance the ADVERSE way
rests a DAY LIMIT at the signal price (rest of today, cancelled 15:10 IST) instead of skipping; a good-way move still
skips. Fill -> the engine's normal post-fill path (row + SL, unwind if the SL fails). No network."""
import datetime as dt
import os
import tempfile
from contextlib import closing

import pytest

import kotak_live_feed
import kotak_real_orders as kro
import main

T1100 = dt.datetime(2026, 12, 9, 11, 0)
T1510 = dt.datetime(2026, 12, 9, 15, 10)


class FakeKotak:
    def __init__(self):
        self.calls = []
        self.statuses = []  # popped per limit_order_status read; last one repeats
        self.sl_ok = True

    def status(self, oid):
        self.calls.append(("status", oid))
        return self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]


def _st(status, fq=None, avg=None):
    return {"status": status, "filled_qty": fq, "avg_price": avg, "detail": "why" if status == "rejected" else None,
            "row": {}}


@pytest.fixture
def env(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    fk = FakeKotak()
    fk.statuses = [_st("open", 0)]
    clock = {"now": T1100}
    monkeypatch.setattr(main, "ist_now", lambda: clock["now"])
    for name, val in {
        "is_real_swing_trading_enabled": lambda: True, "_select_swing_exit_variant": lambda *a, **k: None,
        "_select_short_swing_exit_variant": lambda *a, **k: None, "_swing_real_entry_session_open": lambda: True,
        "_maybe_place_swing_option_leg": lambda *a, **k: None, "_etf_entry_range_ok": lambda s: (True, ""),
        "_news_gate_entry": lambda *a, **k: False, "_is_strategy_viable_for_real_money": lambda s: True,
        "swing_entry_cutoff_min": lambda n: 24 * 60, "get_scheduler_capital_inr": lambda: 1_000_000.0,
        "_real_swing_qty_by_risk": lambda *a, **k: 10, "_sector_cap_blocks": lambda *a, **k: None,
        "_dp_min_notional_block": lambda *a, **k: None, "_dp_charge_verdict": lambda *a, **k: None,
        "_real_loss_budget": lambda c: {"real_pnl_today": 0.0, "ok": True, "detail": None},
        "_load_viable_overrides": lambda: None, "_effective_real_daily_cap_inr": lambda c: 1_000_000.0,
        "_flag_real_risk_after_fill": lambda *a, **k: None, "_sync_real_positions_swing_external": lambda c: None,
        "_sync_signal_state_swing_external": lambda c: None, "sync_generic_tables_external": lambda *a, **k: 0,
        "SHORT_SWING_OVERNIGHT_PRODUCT_CONFIRMED": True,
        "_maybe_place_real_swing_exit": lambda c, s, reason=None: fk.calls.append(("unwind", s, reason)),
        "_ensure_resting_short_sl": lambda k, q, p: (fk.calls.append(("short_sl", k, q, p)) or
                                                     ({"ok": True, "order_id": "SSL1", "trigger_price": p}
                                                      if fk.sl_ok else {"ok": False, "detail": "nope"})),
    }.items():
        monkeypatch.setattr(main, name, val)
    for name, val in {
        "stop_placeable_for_entry": lambda *a, **k: (True, "ok"),
        "_tick_size_for": lambda s: 0.05,
        "place_real_entry": lambda k, q, p, **kw: (fk.calls.append(("mkt", k, q, p)) or
                                                   {"ok": True, "qty": q, "fill_price": p, "order_id": "M1",
                                                    "fill_price_confirmed": True}),
        "place_real_short_entry": lambda k, q, p, **kw: (fk.calls.append(("mkt_short", k, q, p)) or
                                                         {"ok": True, "qty": q, "fill_price": p, "order_id": "M2",
                                                          "fill_price_confirmed": True}),
        "place_real_limit_entry": lambda k, q, p, **kw: (fk.calls.append(("limit", k, q, p)) or
                                                         {"ok": True, "order_id": "L1", "limit_price": p}),
        "place_real_short_limit_entry": lambda k, q, p, **kw: (fk.calls.append(("limit_short", k, q, p)) or
                                                               {"ok": True, "order_id": "L2", "limit_price": p}),
        "limit_order_status": fk.status,
        "cancel_limit_entry": lambda oid: (fk.calls.append(("cancel", oid)) or {"ok": True}),
        "ensure_resting_sl": lambda k, q, p: (fk.calls.append(("sl", k, q, p)) or
                                              ({"ok": True, "order_id": "SL1", "trigger_price": p}
                                               if fk.sl_ok else {"ok": False, "detail": "nope"})),
        "place_real_short_cover": lambda k, q, **kw: (fk.calls.append(("cover", k, q)) or
                                                      {"ok": True, "order_id": "C1", "qty": q}),
    }.items():
        monkeypatch.setattr(kro, name, val)
    fk.ltp = {"ltp": 103.0}
    monkeypatch.setattr(kotak_live_feed, "get_live_ticks",
                        lambda: {"TCS.NS": {"ltp": fk.ltp["ltp"], "trading_symbol": "TCS-EQ"}})
    fk.clock = clock
    with closing(main.get_db()) as c:
        fk.conn = c
        yield fk


def _kinds(fk):
    return [c[0] for c in fk.calls]


def _status(conn):
    r = conn.execute("SELECT status, filled_qty FROM pending_limit_entries").fetchone()
    return tuple(r) if r else None


def _attempts(conn, symbol="TCS.NS"):
    return [r[0] for r in conn.execute("SELECT status FROM real_trades WHERE symbol = ? ORDER BY rowid", (symbol,))]


def test_adverse_long_move_rests_a_limit_and_sends_no_market_order(env):
    main._maybe_place_real_swing_entry(env.conn, "TCS.NS", 10, 100.0, 95.0, "gap_and_go")
    assert ("limit", "TCS-EQ", 10, 100.0) in env.calls and "mkt" not in _kinds(env)
    assert _status(env.conn) == ("resting", 0)
    assert "limit_entry_resting" in _attempts(env.conn)
    ev = env.conn.execute("SELECT event, detail FROM real_order_events WHERE event = 'limit_resting'").fetchone()
    assert ev and "reason" in (ev[1] or "")
    assert env.conn.execute("SELECT 1 FROM real_positions_swing").fetchone() is None


def test_good_way_long_move_still_skips(env):
    env.ltp["ltp"] = 97.0  # 3% below the signal price: good for a long, still out of tolerance
    main._maybe_place_real_swing_entry(env.conn, "TCS.NS", 10, 100.0, 95.0, "gap_and_go")
    assert "skipped_price_out_of_tolerance" in _attempts(env.conn)
    assert _status(env.conn) is None and "limit" not in _kinds(env)


def test_within_tolerance_still_market(env):
    env.ltp["ltp"] = 101.0
    main._maybe_place_real_swing_entry(env.conn, "TCS.NS", 10, 100.0, 95.0, "gap_and_go")
    assert "mkt" in _kinds(env) and "sl" in _kinds(env) and _status(env.conn) is None
    assert env.conn.execute("SELECT qty, sl_order_id FROM real_positions_swing").fetchone()[:] == (10, "SL1")


def test_fill_runs_the_normal_post_fill_path(env):
    main._maybe_place_real_swing_entry(env.conn, "TCS.NS", 10, 100.0, 95.0, "gap_and_go")
    env.statuses = [_st("complete", 10, 99.95)]
    assert main._pending_limit_entries_poll(env.conn) == {"filled": 1}
    assert _status(env.conn) == ("filled", 10)
    row = env.conn.execute("SELECT qty, entry_price, entry_order_id, sl_order_id FROM real_positions_swing").fetchone()
    assert tuple(row) == (10, 99.95, "L1", "SL1")
    assert ("sl", "TCS-EQ", 10, 95.0) in env.calls and "confirmed" in _attempts(env.conn)
    assert main._pending_limit_entries_poll(env.conn) == {}  # never acted on twice


def test_fill_with_sl_failure_unwinds(env):
    main._maybe_place_real_swing_entry(env.conn, "TCS.NS", 10, 100.0, 95.0, "gap_and_go")
    env.sl_ok = False
    env.statuses = [_st("complete", 10, 100.0)]
    main._pending_limit_entries_poll(env.conn)
    assert ("unwind", "TCS.NS", "entry_sl_failed_unwind") in env.calls


def test_expiry_cancels_and_logs_skipped_limit_expired(env):
    main._maybe_place_real_swing_entry(env.conn, "TCS.NS", 10, 100.0, 95.0, "gap_and_go")
    env.statuses = [_st("open", 0)]
    assert main._pending_limit_entries_poll(env.conn) == {"resting": 1}  # before 15:10 nothing changes
    env.clock["now"] = T1510
    env.statuses = [_st("open", 0), _st("cancelled", 0)]
    assert main._pending_limit_entries_poll(env.conn) == {"expired": 1}
    assert ("cancel", "L1") in env.calls and _status(env.conn) == ("expired", 0)
    assert "skipped_limit_expired" in _attempts(env.conn)
    assert env.conn.execute("SELECT 1 FROM real_positions_swing").fetchone() is None


def test_cancel_racing_a_fill_is_a_fill(env):
    main._maybe_place_real_swing_entry(env.conn, "TCS.NS", 10, 100.0, 95.0, "gap_and_go")
    env.clock["now"] = T1510
    env.statuses = [_st("open", 0), _st("complete", 10, 100.0)]
    assert main._pending_limit_entries_poll(env.conn) == {"filled": 1}
    assert env.conn.execute("SELECT qty FROM real_positions_swing").fetchone()[0] == 10


def test_partial_at_expiry_keeps_filled_part_with_sl(env):
    main._maybe_place_real_swing_entry(env.conn, "TCS.NS", 10, 100.0, 95.0, "gap_and_go")
    env.clock["now"] = T1510
    env.statuses = [_st("open", 4), _st("cancelled", 4, 100.0)]
    main._pending_limit_entries_poll(env.conn)
    assert _status(env.conn) == ("filled", 4)
    assert env.conn.execute("SELECT qty FROM real_positions_swing").fetchone()[0] == 4
    assert ("sl", "TCS-EQ", 4, 95.0) in env.calls


def test_partial_mid_day_cancels_rest_and_protects_at_once(env):
    # B-1949 review: a partial fill before 15:10 must not sit without an SL waiting for the remainder.
    main._maybe_place_real_swing_entry(env.conn, "TCS.NS", 10, 100.0, 95.0, "gap_and_go")
    env.statuses = [_st("open", 3), _st("cancelled", 3, 100.0)]
    main._pending_limit_entries_poll(env.conn)
    assert _status(env.conn) == ("filled", 3)
    assert ("sl", "TCS-EQ", 3, 95.0) in env.calls


def test_open_unfilled_mid_day_keeps_resting(env):
    main._maybe_place_real_swing_entry(env.conn, "TCS.NS", 10, 100.0, 95.0, "gap_and_go")
    env.statuses = [_st("open", 0)]
    main._pending_limit_entries_poll(env.conn)
    assert _status(env.conn)[0] == "resting"


def test_rejected_is_logged(env):
    main._maybe_place_real_swing_entry(env.conn, "TCS.NS", 10, 100.0, 95.0, "gap_and_go")
    env.statuses = [_st("rejected")]
    assert main._pending_limit_entries_poll(env.conn) == {"rejected": 1}
    assert _status(env.conn)[0] == "rejected" and "failed" in _attempts(env.conn)


def test_resting_limit_counts_as_held_and_reserves_spend(env):
    main._maybe_place_real_swing_entry(env.conn, "TCS.NS", 10, 100.0, 95.0, "gap_and_go")
    assert main._symbol_held_anywhere(env.conn, "TCS.NS") == "pending_limit_entries"
    assert main._real_today_spent_inr(env.conn) == pytest.approx(1000.0)
    main._maybe_place_real_swing_entry(env.conn, "TCS.NS", 10, 100.0, 95.0, "gap_and_go")
    assert _attempts(env.conn)[-1] == "skipped_already_open"
    main._maybe_place_real_swing_short_entry(env.conn, "TCS.NS", 10, 100.0, 105.0, "s_tag")
    assert _attempts(env.conn)[-1] == "skipped_already_open"


def test_short_adverse_move_rests_limit_and_fill_places_buy_stop(env):
    env.ltp["ltp"] = 97.0  # 3% below: adverse for a short
    main._maybe_place_real_swing_short_entry(env.conn, "TCS.NS", 10, 100.0, 105.0, "s_tag")
    assert ("limit_short", "TCS-EQ", 10, 100.0) in env.calls and "mkt_short" not in _kinds(env)
    assert _status(env.conn) == ("resting", 0)
    env.statuses = [_st("complete", 10, 100.05)]
    main._pending_limit_entries_poll(env.conn)
    row = env.conn.execute("SELECT qty, entry_price, sl_order_id FROM real_positions_swing_short").fetchone()
    assert tuple(row) == (10, 100.05, "SSL1")


def test_short_good_way_still_skips_and_sl_failure_covers(env):
    env.ltp["ltp"] = 103.0  # above the signal price: good for a short
    main._maybe_place_real_swing_short_entry(env.conn, "TCS.NS", 10, 100.0, 108.0, "s_tag")
    assert "skipped_price_out_of_tolerance" in _attempts(env.conn) and _status(env.conn) is None
    env.ltp["ltp"] = 97.0
    env.sl_ok = False
    main._maybe_place_real_swing_short_entry(env.conn, "TCS.NS", 10, 100.0, 105.0, "s_tag")
    env.statuses = [_st("complete", 10, 100.0)]
    main._pending_limit_entries_poll(env.conn)
    assert ("cover", "TCS-EQ", 10) in env.calls


def test_pending_limit_entries_survive_a_simulated_wipe(monkeypatch):
    assert "pending_limit_entries" in main._GENERIC_MIRROR_T1
    assert "pending_limit_entries" in main._GENERIC_MIRROR_UPSTASH_TABLES
    store = {}
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "http://fake")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "t")
    monkeypatch.setattr(main, "_upstash_get", lambda k: store.get(k))
    monkeypatch.setattr(main, "_upstash_set", lambda k, v: store.__setitem__(k, v))
    main._generic_mirror_hydrated.clear()
    main._generic_mirror_last_hash.clear()
    for _ in range(2):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        monkeypatch.setattr(main, "DB_PATH", path)
        main.init_db()
        main._generic_mirror_hydrated.clear()
        main.hydrate_generic_tables_from_external(only=("pending_limit_entries",))
        with closing(main.get_db()) as c:
            if not c.execute("SELECT 1 FROM pending_limit_entries").fetchone():
                c.execute("INSERT INTO pending_limit_entries (day, engine, symbol, strategy, qty, limit_price, "
                          "order_id, status) VALUES ('2026-12-09', 'swing', 'TCS.NS', 'gap_and_go', 10, 100.0, "
                          "'L1', 'resting')")
                c.commit()
                main.sync_generic_tables_external(only=("pending_limit_entries",))
            else:
                assert tuple(c.execute("SELECT symbol, status, order_id FROM pending_limit_entries").fetchone()) == \
                    ("TCS.NS", "resting", "L1")
                return
    pytest.fail("pending_limit_entries row was not restored after the wipe")


_REAL_DP_MIN = main._dp_min_notional_block


@pytest.mark.parametrize("left,want", [(25.0, None), (245.0, 49), (1000.0, 60)])
def test_a_delivery_buy_cut_by_the_loss_room_still_meets_the_minimum(env, monkeypatch, left, want):
    """B-2263 (BPCL 30-Dec-2026: 5 shares, Rs 1,489.50): the Rs 4,720 minimum also holds after the daily-loss cut."""
    env.ltp["ltp"] = 100.0
    monkeypatch.setattr(main, "_dp_min_notional_block", _REAL_DP_MIN)
    monkeypatch.setattr(main, "_real_swing_qty_by_risk", lambda *a, **k: 60)
    monkeypatch.setattr(main, "_real_loss_budget", lambda c: {"real_pnl_today": 0.0, "ok": True, "detail": None, "left_inr": left})
    main._maybe_place_real_swing_entry(env.conn, "TCS.NS", 60, 100.0, 95.0, "gap_and_go")
    if want is None:
        assert "mkt" not in _kinds(env) and _attempts(env.conn)[-1] == "skipped_dp_min_notional"
    else:
        assert ("mkt", "TCS-EQ", want, 100.0) in env.calls


def test_one_share_of_idea_is_not_bought(env, monkeypatch):
    """B-2263 (IDEA 30-Dec-2026 12:23 IST): 1 share at Rs 10.06, stop 9.51, Rs 0.80 of loss room left: no order."""
    env.ltp["ltp"] = 10.06
    monkeypatch.setattr(main, "_dp_min_notional_block", _REAL_DP_MIN)
    monkeypatch.setattr(main, "_real_swing_qty_by_risk", lambda *a, **k: 735)
    monkeypatch.setattr(main, "_real_loss_budget", lambda c: {"real_pnl_today": 0.0, "ok": True, "detail": None, "left_inr": 0.8})
    main._maybe_place_real_swing_entry(env.conn, "TCS.NS", 735, 10.06, 9.51, "gap_and_go")
    assert "mkt" not in _kinds(env) and _attempts(env.conn)[-1] == "skipped_dp_min_notional"
