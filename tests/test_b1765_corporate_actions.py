"""B-1765 / B-1767: bonus/split re-base of held positions, the price-gap guard, and the partial T1 stop.

Live TECHM 30-Nov-2026: 1:1 bonus ex-date, held 4 @ 1847.6 with stop 1764.5; LTP 906. The bot had no corporate-action
handling, read the stop as breached, and sent 14 market SELLs plus a SELL SL far above the market (all rejected by
Kotak RMS "Check T1 holdings ... Used:4, Available:2")."""
import datetime as dt
import json
import os
import tempfile
from contextlib import closing
from unittest.mock import patch

import corporate_actions as ca
import kotak_real_orders
import main


def _fresh_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    main.DB_PATH = path
    main.init_db()


def test_parse_factor_bonus_split_consolidation_and_ignores_dividend():
    assert ca.parse_factor("Bonus 1:1") == 0.5
    assert abs(ca.parse_factor("Bonus 1:2") - 2 / 3) < 1e-9
    assert ca.parse_factor("Bonus 3:1") == 0.25
    assert ca.parse_factor("Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share") == 0.2
    assert ca.parse_factor("Face Value Split (Sub-Division) - From Re 1/- Per Share To Re 0.50/- Per Share") == 0.5
    assert ca.parse_factor("Consolidation of shares from Rs 1 to Rs 10") == 10.0
    assert ca.parse_factor("Interim Dividend - Rs 15 Per Share") is None
    assert ca.parse_factor("Rights 1:5 @ Premium Rs 100") is None


def test_suspect_factor_and_needs_scaling():
    assert ca.suspect_factor(906, 1764.5) == 0.5
    assert ca.suspect_factor(913.3, 1764.5) == 0.5
    assert ca.suspect_factor(906, 950) is None  # a normal move
    assert ca.suspect_factor(0, 950) is None
    assert ca.needs_scaling(1847.6, 906, 0.5) is True
    assert ca.needs_scaling(923.8, 906, 0.5) is False  # already re-based


def _seed_techm(conn):
    conn.execute("INSERT INTO real_positions_swing (symbol, kotak_trading_symbol, qty, entry_price, entry_order_id, "
                 "opened_at, day, stop_loss, sl_order_id, sl_trigger_price, strategy) VALUES "
                 "('TECHM.NS', 'TECHM-EQ', 4, 1847.6, 'E1', 1795751681.0, '2026-11-27', 1764.4856, NULL, 1764.5, 's')")
    conn.execute("INSERT INTO swing_entry_stop (symbol, entry_stop, set_at, source) VALUES ('TECHM.NS', 1764.5, 1, 't')")
    conn.execute("INSERT INTO real_positions_swing (symbol, kotak_trading_symbol, qty, entry_price, entry_order_id, "
                 "opened_at, day, stop_loss, sl_order_id, sl_trigger_price, strategy) VALUES "
                 "('INFY.NS', 'INFY-EQ', 2, 1500.0, 'E2', 1.0, '2026-11-30', 1450.0, NULL, 1450.0, 's')")  # after ex
    ts = (dt.datetime(2026, 11, 30, 13, 0) - dt.datetime(1970, 1, 1)).total_seconds() - 19800
    conn.execute("INSERT INTO trades (ts, symbol, action, qty, price, fx_to_inr, strategy, raw_payload) VALUES "
                 "(?, 'TECHM.NS', 'sell', 4, 906, 1.0, ?, ?)",
                 (ts, main.SWING_STRATEGY_TAG, json.dumps({"exit_reason": "oneil_stop_hit"})))
    conn.commit()


def _fake_fetch(base, since, until):
    ev = {"TECHM": [{"ex_date": dt.date(2026, 11, 30), "factor": 0.5, "purpose": "Bonus 1:1", "source": "nse"}],
          "INFY": [{"ex_date": dt.date(2026, 11, 30), "factor": 0.5, "purpose": "Bonus 1:1", "source": "nse"}]}
    return {"events": [e for e in ev.get(base, []) if since <= e["ex_date"] <= until], "errors": [], "checked": True}


def test_techm_bonus_rebases_stop_entry_and_voids_false_paper_stop_exit_once():
    _fresh_db()
    with closing(main.get_db()) as conn:
        _seed_techm(conn)
        assert main._swing_paper_exit_on_record(conn, "TECHM.NS") == "oneil_stop_hit"
        s = main._apply_corporate_actions(conn, today=dt.date(2026, 12, 1), fetch=_fake_fetch,
                                          live_fn=lambda sym: 906.0)
        r = conn.execute("SELECT * FROM real_positions_swing WHERE symbol = 'TECHM.NS'").fetchone()
        assert abs(r["entry_price"] - 923.8) < 1e-6 and abs(r["sl_trigger_price"] - 882.25) < 1e-6
        assert abs(r["stop_loss"] - 882.2428) < 1e-3
        assert r["qty"] == 4  # real share count follows Kotak, never edited here
        assert conn.execute("SELECT entry_stop FROM swing_entry_stop WHERE symbol = 'TECHM.NS'").fetchone()[0] == 882.25
        assert main._swing_paper_exit_on_record(conn, "TECHM.NS") is None  # the false stop exit is void
        infy = conn.execute("SELECT * FROM real_positions_swing WHERE symbol = 'INFY.NS'").fetchone()
        assert infy["entry_price"] == 1500.0  # opened on the ex-date: already in the new scale
        assert {a["symbol"] for a in s["applied"]} == {"TECHM"}  # INFY: ex-date not after its entry
        # a second pass (or a restart) never halves it again
        main._apply_corporate_actions(conn, today=dt.date(2026, 12, 2), fetch=_fake_fetch, live_fn=lambda sym: 906.0)
        assert abs(conn.execute("SELECT entry_price FROM real_positions_swing WHERE symbol = 'TECHM.NS'")
                   .fetchone()[0] - 923.8) < 1e-6


def test_journal_lost_does_not_double_apply_when_live_price_known():
    _fresh_db()
    with closing(main.get_db()) as conn:
        _seed_techm(conn)
        main._apply_corporate_actions(conn, today=dt.date(2026, 12, 1), fetch=_fake_fetch, live_fn=lambda s: 906.0)
        conn.execute("DELETE FROM corporate_action_applied")
        conn.commit()
        main._apply_corporate_actions(conn, today=dt.date(2026, 12, 1), fetch=_fake_fetch, live_fn=lambda s: 906.0)
        assert abs(conn.execute("SELECT entry_price FROM real_positions_swing WHERE symbol = 'TECHM.NS'")
                   .fetchone()[0] - 923.8) < 1e-6


def test_paper_qty_scaled_for_paper_rows():
    _fresh_db()
    with closing(main.get_db()) as conn:
        conn.execute("INSERT INTO signal_state_swing (symbol, strategy, entry_day, entry_price, initial_stop_loss, qty, "
                     "entry_ts, fx_to_inr, atr_at_entry) VALUES ('TECHM.NS', 'x', '2026-11-27', 1847.6, 1764.5, 4, 1, "
                     "1.0, 40.0)")
        conn.commit()
        main._apply_corporate_actions(conn, today=dt.date(2026, 12, 1), fetch=_fake_fetch, live_fn=lambda s: 0.0)
        r = conn.execute("SELECT * FROM signal_state_swing WHERE symbol = 'TECHM.NS'").fetchone()
        assert r["qty"] == 8 and abs(r["initial_stop_loss"] - 882.25) < 1e-6 and r["atr_at_entry"] == 20.0


def test_unchecked_source_applies_nothing_and_reports():
    _fresh_db()
    with closing(main.get_db()) as conn:
        _seed_techm(conn)
        s = main._apply_corporate_actions(conn, today=dt.date(2026, 12, 1),
                                          fetch=lambda b, a, c: {"events": [], "errors": ["down"], "checked": False},
                                          live_fn=lambda s: 906.0)
        assert "TECHM" in s["unchecked"] and not s["applied"]


def test_breach_exit_held_on_bonus_sized_gap_without_touching_kotak():
    _fresh_db()
    with closing(main.get_db()) as conn:
        _seed_techm(conn)
        with patch.object(main, "_apply_corporate_actions", return_value={}), \
             patch.object(main, "_kotak_holdings_open_by_trdsym", side_effect=AssertionError("no Kotak call")), \
             patch.object(kotak_real_orders, "cancel_all_open_sells", side_effect=AssertionError("no cancel")):
            assert main._swing_stop_breached_exit(conn, "TECHM.NS", 1764.5, 913.3) is True
        ev = conn.execute("SELECT * FROM real_order_events WHERE symbol = 'TECHM.NS' AND event = "
                          "'held_suspected_corporate_action'").fetchall()
        assert ev


def test_paper_stop_exit_not_sent_on_bonus_sized_gap():
    _fresh_db()
    with closing(main.get_db()) as conn:
        _seed_techm(conn)
        with patch.object(main, "_real_swing_exit_session_open", return_value=True), \
             patch.object(main, "_swing_live_ltp", return_value=906.0), \
             patch.object(main, "_apply_corporate_actions", return_value={}), \
             patch.object(main, "_kotak_swing_symbol_still_held", side_effect=AssertionError("no Kotak call")):
            main._maybe_place_real_swing_exit(conn, "TECHM.NS", reason="oneil_stop_hit")
        assert conn.execute("SELECT qty FROM real_positions_swing WHERE symbol = 'TECHM.NS'").fetchone()[0] == 4


def test_t1_available_partial_stop():
    rej = {"ok": False, "detail": "order 1 rejected: RMS:Rule: Check T1 holdings including TT/BE/Z/T/TS ,Used:4.00, "
                                  "Available:2.00  for entity"}
    assert kotak_real_orders._t1_available_qty(rej["detail"]) == 2
    assert kotak_real_orders._t1_available_qty("Order price is outside the valid price range") is None
    calls = []

    def once(sym, qty, trig, **kw):
        calls.append(qty)
        return dict(rej) if qty == 4 else {"ok": True, "order_id": "SL2", "trigger_price": trig}

    with patch.object(kotak_real_orders, "_place_real_stop_loss_once", side_effect=once), \
         patch.object(kotak_real_orders, "apply_entry_day_floor", side_effect=lambda s, t, side: (t, {})), \
         patch.object(kotak_real_orders, "_preclamp_long_stop", side_effect=lambda s, t: (t, None)), \
         patch.object(kotak_real_orders, "clamp_stop_to_market", side_effect=lambda s, t, side: (t, {})):
        r = kotak_real_orders._place_real_stop_loss_unlocked("TECHM-EQ", 4, 882.25)
    assert calls == [4, 2] and r["ok"] and r["partial_qty"] == 2


def test_journal_is_mirrored_tier1():
    assert "corporate_action_applied" in main._GENERIC_MIRROR_TABLES
    assert "corporate_action_applied" in main._GENERIC_MIRROR_T1
    assert "corporate_action_applied" not in main._GENERIC_MIRROR_GIT_TIER
