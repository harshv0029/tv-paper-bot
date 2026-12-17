"""B-1964 (user 2026-12-10 "account level daily at max 2% of all invested and idle money should not be breached for
loss booked for the day, I mean realised loss" / "Build 1964"): the daily realised-loss cap is daily_risk_pct of
cash + invested, and every real entry must fit with today's realised loss plus every open position's SL loss."""
import inspect
import os
import tempfile
from contextlib import closing
from unittest.mock import MagicMock, patch

import main


def _db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    main.DB_PATH = path
    main.init_db()
    main.UPSTASH_REDIS_REST_URL = None
    main.UPSTASH_REDIS_REST_TOKEN = None
    main._day_open_capital_cache.update(day=None, value=None, upstash_miss_day=None)
    return path


def _insert(conn, table, **vals):
    cols = conn.execute(f"PRAGMA table_info({table})").fetchall()
    row = {}
    for c in cols:
        name, typ, notnull, dflt = c[1], (c[2] or "").upper(), c[3], c[4]
        if name in vals:
            row[name] = vals[name]
        elif notnull and dflt is None and not c[5]:
            row[name] = 0 if ("INT" in typ or "REAL" in typ) else "x"
    conn.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
    conn.commit()


def _holdings(rows):
    fake = MagicMock()
    fake.holdings.return_value = {"data": rows}
    return fake


def test_base_is_cash_plus_holdings_at_cost():
    _db()
    with closing(main.get_db()) as conn, patch("main.get_scheduler_capital_inr", return_value=30000.0), \
            patch.dict("sys.modules", {"kotak_neo": _holdings([
                {"exchangeSegment": "nse_cm", "quantity": "10", "averagePrice": "500"},
                {"exchangeSegment": "bse_cm", "quantity": "4", "averagePrice": "250"},
                {"exchangeSegment": "nse_fo", "quantity": "50", "averagePrice": "100"}])}):
        assert main._day_open_account_value_inr(conn) == 36000.0


def test_base_falls_back_to_cash_when_holdings_unreadable_and_retries():
    _db()
    bad = MagicMock()
    bad.holdings.side_effect = RuntimeError("session")
    with closing(main.get_db()) as conn, patch("main.get_scheduler_capital_inr", return_value=30000.0):
        with patch.dict("sys.modules", {"kotak_neo": bad}):
            assert main._day_open_account_value_inr(conn) == 30000.0  # stricter, never looser
        assert main._day_open_acct_cache["value"] is None
        main._day_open_acct_cache["retry_at"] = 0.0
        with patch.dict("sys.modules", {"kotak_neo": _holdings([
                {"exchangeSegment": "nse_cm", "quantity": "2", "averagePrice": "1000"}])}):
            assert main._day_open_account_value_inr(conn) == 32000.0


def test_cap_left_counts_realised_loss_and_open_sl_risk():
    _db()
    with closing(main.get_db()) as conn:
        _insert(conn, "real_positions", symbol="A.NS", kotak_trading_symbol="A-EQ", qty=10, entry_price=100.0,
                sl_trigger_price=95.0)                                    # long: 10 x 5 = 50
        _insert(conn, "real_positions_short", symbol="B.NS", kotak_trading_symbol="B-EQ", qty=5, entry_price=200.0,
                sl_trigger_price=204.0)                                   # short: 5 x 4 = 20
        _insert(conn, "real_positions_swing", symbol="C.NS", kotak_trading_symbol="C-EQ", qty=4, entry_price=100.0,
                stop_loss=110.0)                                          # trailed above entry: 0
        _insert(conn, "real_positions_swing_short", symbol="D.NS", kotak_trading_symbol="D-EQ", qty=2,
                entry_price=50.0, stop_loss=55.0)                         # short swing: 2 x 5 = 10
        reserved = main._real_open_reserved_risk_inr(conn)
        assert reserved == 80.0
        with patch("main.get_scheduler_capital_inr", return_value=30000.0), \
                patch("main.get_real_pnl_today_inr", return_value=-200.0), \
                patch.dict("sys.modules", {"kotak_neo": _holdings([
                    {"exchangeSegment": "nse_cm", "quantity": "20", "averagePrice": "1000"}])}):
            lc = main._real_loss_budget(conn)
    pct = lc["pct"]
    assert lc["account_base_inr"] == 50000.0
    assert abs(lc["cap_inr"] - 50000.0 * pct / 100) < 1e-6
    assert lc["open_reserved_inr"] == 80.0
    assert abs(lc["left_inr"] - (50000.0 * pct / 100 - 200.0 - 80.0)) < 0.01


def test_position_without_stop_reserves_the_fallback_pct():
    _db()
    with closing(main.get_db()) as conn:
        _insert(conn, "real_positions", symbol="E.NS", kotak_trading_symbol="E-EQ", qty=10, entry_price=100.0)
        assert main._real_open_reserved_risk_inr(conn) == 10 * 100.0 * main.REAL_RISK_NO_STOP_PCT / 100


def test_entry_fit_shrinks_then_skips():
    lc = {"left_inr": 100.0, "cap_inr": 600.0, "pct": 2.0, "account_base_inr": 30000.0, "real_pnl_today": -400.0,
          "open_reserved_inr": 100.0}
    assert main._real_entry_risk_fit(lc, 5.0, 10) == (10, None)          # 50 <= 100: full qty
    q, why = main._real_entry_risk_fit(lc, 30.0, 10)                      # only 3 fit
    assert q == 3 and "B-1964" in why and "fits qty 3" in why
    q, why = main._real_entry_risk_fit(lc, 30.0, 60, lot=30)              # a lot risks 900 > 100: none fit
    assert q == 0 and why
    lc["left_inr"] = -5.0                                                 # already over: nothing fits
    assert main._real_entry_risk_fit(lc, 1.0, 1)[0] == 0


def test_every_real_entry_path_checks_the_fit():
    """Per-category coverage: intraday buy, intraday short, swing, swing-short, single-leg options (via left_inr),
    straddle. Multi-leg (View 7) and futures (Views 8/9) are paper only."""
    for fn in (main._maybe_place_real_entry, main._maybe_place_real_short_entry, main._maybe_place_real_swing_entry,
               main._maybe_place_real_swing_short_entry, main._straddle_signal_core):
        assert "_real_entry_risk_fit(" in inspect.getsource(fn), fn.__name__
    for fn in (main._real_fo_buy_contract_unlocked, main._single_leg_lots_fn):
        assert 'left_inr' in inspect.getsource(fn), fn.__name__
