"""B-2097: a real short's Kotak stop must follow the strategy stop. BANKINDIA 22-Dec-2026: a T1 flag left by a 12-Oct
delivery-sell rejection blocked every stop move of an intraday short whose stop was resting fine."""
import time
from contextlib import closing
from unittest.mock import patch

import pandas as pd

import main
import tests.test_short_stop_loss_tick_sync as base
from tests.test_news_real_short_b1552 import SYM, TAG, _pre_flatten_ts
from tests.test_short_stop_loss_tick_sync import _fresh_db, _insert_open_real_short, _nse_session_open  # noqa: F401


def _flag(conn, sym):
    main._flag_if_t1_restricted(conn, sym, base._LIVE_REJECTED_T1T2T["data"][0]["rejLongDesc"])
    assert main._is_t1_restricted(conn, sym)


def _sync(conn, modify, fn=None, sym="TCS.NS"):
    with patch("kotak_real_orders.modify_resting_stop", return_value=modify) as mod, \
            patch("kotak_real_orders.cancel_real_order") as cancel, \
            patch("main._real_sl_order_is_live", return_value=True), \
            patch("main._reconcile_real_qty_short", side_effect=lambda c, r: r), \
            patch("main._reconcile_real_qty", side_effect=lambda c, r: r), \
            patch("main._kotak_symbol_still_open_short", return_value=True), \
            patch("main._kotak_symbol_still_open", return_value=True), \
            patch("main._place_real_stop_loss_with_retry_short") as place_s, \
            patch("main._place_real_stop_loss_with_retry") as place_l:
        (fn or main._maybe_sync_real_stop_loss_short)(conn, sym)
    cancel.assert_not_called(), place_s.assert_not_called(), place_l.assert_not_called()
    return mod


def test_t1_flag_does_not_block_tightening_a_resting_short_stop():
    _fresh_db()
    with closing(main.get_db()) as c:
        _insert_open_real_short(c, entry_price=2100.0, sl_order_id="SL-OLD", sl_trigger_price=2163.0, stop_loss=2107.0)
        _flag(c, "TCS.NS")
        c.execute("UPDATE real_positions_short SET protection_degraded_since = 1.0")
        mod = _sync(c, {"ok": True, "trigger_price": 2107.0})
        mod.assert_called_once()
        r = c.execute("SELECT * FROM real_positions_short").fetchone()
        assert r["sl_trigger_price"] == 2107.0 and r["sl_order_id"] == "SL-OLD"
        assert r["protection_degraded_since"] is None


def test_t1_flag_and_refused_modify_keeps_the_resting_stop():
    _fresh_db()
    with closing(main.get_db()) as c:
        _insert_open_real_short(c, entry_price=2100.0, sl_order_id="SL-OLD", sl_trigger_price=2163.0, stop_loss=2107.0)
        _flag(c, "TCS.NS")
        _sync(c, {"ok": False, "detail": "refused"})  # asserts: no cancel, no new order
        r = c.execute("SELECT * FROM real_positions_short").fetchone()
        assert r["sl_trigger_price"] == 2163.0 and r["sl_order_id"] == "SL-OLD"
        assert r["protection_degraded_since"] is None  # a stop is resting: not degraded


def test_t1_flag_does_not_block_raising_a_resting_long_stop():
    _fresh_db()
    with closing(main.get_db()) as c:
        day = main.ist_now().strftime("%Y-%m-%d")
        c.execute("INSERT INTO real_positions (symbol, kotak_trading_symbol, qty, entry_price, entry_order_id, opened_at, "
                  "day, sl_order_id, sl_trigger_price) VALUES ('TCS.NS','TCS-EQ',1,2100,'E1',?,?,'SL-OLD',2060)",
                  (time.time(), day))
        c.execute("INSERT INTO signal_state (symbol, day, status, entry_price, stop_loss, initial_stop_loss, target, qty, "
                  "entry_ts, fx_to_inr, interval) VALUES ('TCS.NS',?,'long',2100,2090,2060,2300,1,?,1.0,'5m')",
                  (day, time.time()))
        c.commit()
        _flag(c, "TCS.NS")
        _sync(c, {"ok": True, "trigger_price": 2090.0}, main._maybe_sync_real_stop_loss).assert_called_once()
        assert c.execute("SELECT sl_trigger_price FROM real_positions").fetchone()[0] == 2090.0


def test_news_trail_reaches_kotak_in_the_same_pass():
    _fresh_db()
    now = _pre_flatten_ts()
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO news_trades (symbol, direction, tag, opened_ts, entry_price, stop_price, mode, status, "
                  "peak_score, publishers_n) VALUES (?, 'short', ?, ?, 100, 103, 'real', 'open', 0.5, 5)", (SYM, TAG, now))
        c.execute("INSERT INTO signal_state_short (symbol, day, status, entry_price, stop_loss, strategy) "
                  "VALUES (?, '2026-12-22', 'short', 100, 103, ?)", (SYM, TAG))
        c.commit()
        stock = {"score": -0.5, "hard_neg": [], "hard_pos": []}
        with patch.object(main, "_maybe_sync_real_stop_loss_short") as sync:
            main._news_trades_step(c, SYM, stock, now, 99.0)
            sync.assert_called_once()
            main._news_trades_step(c, SYM, stock, now, 99.0)  # stop unchanged: no second call
            sync.assert_called_once()
        kept = c.execute("SELECT stop_loss FROM signal_state_short").fetchone()[0]
        assert kept == c.execute("SELECT stop_price FROM news_trades").fetchone()[0] < 103.0


def test_short_engine_never_writes_back_a_looser_stop():
    """The engine reads its row, downloads bars, then writes the stop: a tighter stop written meanwhile must survive."""
    _fresh_db()
    cfg = next(c for c in main.WATCHLIST if c["symbol"].endswith(".NS"))
    sym = cfg["symbol"]
    now = main.dt.datetime.utcnow() + main.dt.timedelta(minutes=330)
    day = now.strftime("%Y-%m-%d")
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO signal_state_short (symbol, day, status, entry_price, stop_loss, initial_stop_loss, target, "
                  "qty, entry_ts, fx_to_inr, interval, strategy) VALUES (?, ?,'short',100,103,103,90,1,?,1.0,'5m',?)",
                  (sym, day, time.time(), TAG))
        c.commit()

    def bars(*a, **k):
        with closing(main.get_db()) as c2:  # the news thread tightens while bars download
            c2.execute("UPDATE signal_state_short SET stop_loss = 100.2")
            c2.commit()
        ts = pd.date_range(day + " 00:05", periods=20, freq="5min", tz="Asia/Kolkata")
        return pd.DataFrame({"Date": ts, "Open": 99.9, "High": 100.0, "Low": 99.8, "Close": 99.9, "Volume": 1000})

    with patch("main.fetch_ohlc", side_effect=bars), patch("main.ist_now", return_value=now), \
            patch("kotak_live_feed.get_live_tick", return_value=None), \
            patch("main._nse_session_minutes", return_value=(0, 1441, 1441, True)):
        res = main._short_signal_core(
            symbol=sym, capital=100000, daily_risk_pct=2, risk_per_trade_pct=1, stop_pct=2, rr=2, sma_fast=9, sma_slow=21,
            interval="5m", tz_offset_min=330, open_min=0, close_min=1440, squareoff_min=1440, trade_weekends=True,
            currency="INR", max_hold_minutes=9999, ma_type="ema", require_real_tradability=False)
    assert res.get("action_taken") == "holding_short", res
    with closing(main.get_db()) as c:
        assert c.execute("SELECT stop_loss FROM signal_state_short").fetchone()[0] == 100.2
