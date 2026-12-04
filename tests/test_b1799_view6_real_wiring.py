"""B-1799 (user 2026-12-01 "build and make it live"): View 6 single-leg paper entries mirrored as real option buys,
gated by View 6's option viability rule (B-1794) and sized per B-1797 (50% of free Kotak cash across View 6 legs,
daily risk cap after realised loss and open reserved risk)."""
import datetime as dt
import os
import tempfile
import time
from contextlib import closing

import pytest

import main

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
T_OK = dt.datetime(2026, 12, 2, 11, 0, tzinfo=IST)
TAG = main.FNO_MOMO_VARIANTS[0]["tag"]
VAR = main.FNO_MOMO_VARIANTS[0]
CAND = {"contract": "NIFTY 02-Dec-2026 25000 CE", "underlying": "NIFTY", "option_type": "CE",
        "row": {"expiryDate": "02-Dec-2026", "strikePrice": 25000.0}}
CONTRACT = {"underlying": "NIFTY", "right": "call", "expiry": "2026-12-02", "strike": 25000.0, "premium": 100.0,
            "kotak_trading_symbol": "NIFTY26D0225000CE", "instrument_token": "1", "exchange_segment": "nse_fo",
            "lot_size": 75}


@pytest.fixture(autouse=True)
def db(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "_fno_option_viable", lambda tag: (True, "Top5"))
    monkeypatch.setattr(main, "_fno_v6_real_contract", lambda *a: (dict(CONTRACT), None))
    monkeypatch.setitem(main._real_capital_cache, "value", 20000.0)
    buys = []
    monkeypatch.setattr(main, "_real_fo_buy_contract", lambda *a, **k: buys.append((a, k)))
    return buys


def _statuses(c):
    return [r[0] for r in c.execute("SELECT status FROM real_fo_trades ORDER BY rowid").fetchall()]


def _leg(c, leg_key, tag, qty=75, entry=80.0, trail=None):
    c.execute("INSERT INTO real_fo_positions (leg_key, underlying, strategy_tag, kotak_trading_symbol, instrument_token, "
              "exchange_segment, expiry, strike, lot_size, qty, entry_price, entry_order_id, opened_at, day, "
              "peak_price, trail_dist) VALUES (?, 'NIFTY', ?, 'S', '1', 'nse_fo', '2026-12-02', 25000, 75, ?, ?, "
              "'<id>', ?, '2026-12-02', ?, ?)", (leg_key, tag, qty, entry, time.time(), entry, trail))
    c.commit()


def test_off_switch_places_nothing(db, monkeypatch):
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: False)
    with closing(main.get_db()) as c:
        assert main._fno_v6_real_entry(c, TAG, VAR, CAND, now=T_OK) == "real_fo_off"
    assert db == []


def test_not_viable_is_logged_skip(db, monkeypatch):
    monkeypatch.setattr(main, "_fno_option_viable", lambda tag: (False, "no_definition"))
    with closing(main.get_db()) as c:
        assert main._fno_v6_real_entry(c, TAG, VAR, CAND, now=T_OK) == "skipped_option_not_viable"
        assert _statuses(c) == ["skipped_option_not_viable"]
    assert db == []


def test_after_last_entry_time(db):
    with closing(main.get_db()) as c:
        st = main._fno_v6_real_entry(c, TAG, VAR, CAND, now=T_OK.replace(hour=14, minute=46))
        assert st == "skipped_after_last_entry_time" and db == []


def test_buy_sized_to_half_free_cash_with_variant_trail(db):
    with closing(main.get_db()) as c:
        main._fno_v6_real_entry(c, TAG, VAR, CAND, "why", now=T_OK)
    (a, k), = db
    assert a[1] == "V6:" + CAND["contract"] and a[4] == TAG and a[5] == "single_leg_v6:" + TAG
    assert k["budget_inr"] == 10000.0                      # 50% of Rs20,000 free cash
    trail = main._fno_momo_trail(VAR)
    assert k["trail_dist"] == round(100.0 * trail, 4)
    assert k["risk_pct"] == trail * 100 and k["risk_pct_exact"] is True  # B-1879: trail only
    assert k["extra_reserved_inr"] == 0.0


def test_open_view6_legs_count_against_the_half(db, monkeypatch):
    monkeypatch.setitem(main._real_capital_cache, "value", 14000.0)
    with closing(main.get_db()) as c:
        _leg(c, "V6:other", "single_leg_v6:x", qty=75, entry=80.0, trail=4.0)  # Rs6,000 open
        # 0.5 x (14,000 + 6,000) - 6,000 = 4,000 < 1 lot (75 x 100 = 7,500)
        assert main._fno_v6_real_entry(c, TAG, VAR, CAND, now=T_OK) == "skipped_money"
        assert _statuses(c) == ["skipped_money"]
        assert main._fno_v6_real_reserved_inr(c) == round(75 * 4.0, 2)  # B-1879: trail only
    assert db == []


def test_unknown_free_cash_and_already_open(db, monkeypatch):
    with closing(main.get_db()) as c:
        _leg(c, "V6:" + CAND["contract"], "single_leg_v6:y")
        assert main._fno_v6_real_entry(c, TAG, VAR, CAND, now=T_OK) == "skipped_already_open"
        c.execute("DELETE FROM real_fo_positions")
        monkeypatch.setitem(main._real_capital_cache, "value", None)
        assert main._fno_v6_real_entry(c, TAG, VAR, CAND, now=T_OK) == "skipped_money"
    assert db == []


def test_paper_close_sells_only_its_own_real_leg(monkeypatch):
    closed = []
    monkeypatch.setattr(main, "_close_real_fo_option_leg", lambda c, r, why: closed.append((r["leg_key"], why)))
    with closing(main.get_db()) as c:
        _leg(c, "V6:" + CAND["contract"], "single_leg_v6:" + TAG)
        main._fno_v6_real_exit(c, {"contract": CAND["contract"], "tag": "someone_else"}, "x")
        assert closed == []
        main._fno_v6_real_exit(c, {"contract": CAND["contract"], "tag": TAG}, "View 6 paper exit trailing_sl")
    assert closed == [("V6:" + CAND["contract"], "View 6 paper exit trailing_sl")]


def test_force_exit_sweep_at_1510_view6_legs_only(monkeypatch):
    closed = []
    monkeypatch.setattr(main, "_close_real_fo_option_leg", lambda c, r, why: closed.append(r["leg_key"]))
    with closing(main.get_db()) as c:
        _leg(c, "V6:a", "single_leg_v6:t")
        _leg(c, "NIFTY:CALL", "single_leg_call")
        assert main._fno_v6_real_sweep(c, now=T_OK.replace(hour=15, minute=9)) == 0
        assert main._fno_v6_real_sweep(c, now=T_OK.replace(hour=15, minute=10)) == 1
    assert closed == ["V6:a"]


def test_hooks_are_wired_in_the_paper_engine():
    import inspect
    assert "_fno_v6_real_entry(conn, tag, variant, cand" in inspect.getsource(main._fno_momo_step)
    assert "_fno_v6_real_exit(conn, row" in inspect.getsource(main._fno_momo_close)
    assert "_fno_v6_real_sweep(conn)" in inspect.getsource(main._fno_momo_tick_hook)
    src = inspect.getsource(main._sync_real_fo_option_sl)
    assert "_fo_option_desired_trigger(row, peak, prev_trigger)" in src  # B-1856: rule shared with the 5s trail loop
    assert 'startswith(FNO_V6_REAL_TAG_PREFIX) and row["trail_dist"]' in inspect.getsource(main._fo_option_desired_trigger)


def test_kotak_sl_trails_at_the_variant_distance(monkeypatch):
    import kotak_real_fo_orders as k
    sent = []
    monkeypatch.setattr(k, "fetch_kotak_option_state", lambda s: {"ok": True, "net_qty": 75, "live_sls": []})
    monkeypatch.setattr(k, "option_sl_precheck", lambda d, ltp: (True, "", d, None))
    monkeypatch.setattr(k, "ensure_option_trailing_sl", lambda s, seg, q, d, live: sent.append(d) or
                        {"ok": True, "order_id": "<id>", "trigger_price": d, "action": "placed"})
    monkeypatch.setattr(main, "_option_ltp", lambda r: 110.0)
    monkeypatch.setattr(main, "_option_feed_high_since", lambda c, r: None)
    monkeypatch.setattr(main, "kotak_real_orders_closing_session", lambda: False)
    with closing(main.get_db()) as c:
        _leg(c, "V6:a", "single_leg_v6:t", entry=100.0, trail=5.0)  # 5% trail on a Rs100 premium
        assert main._sync_real_fo_option_sl(c, "V6:a") == "placed"
    assert sent == [105.0]  # peak 110 - 5, not the engine's default 1% trail (108.9)
