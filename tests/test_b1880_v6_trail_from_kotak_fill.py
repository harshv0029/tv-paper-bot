"""B-1880 (user 2026-12-07 "why did it not follow the LTP using live ticker"): the real option trail starts from
Kotak's own fill, not the pre-trade premium estimate. NIFTY 25850 CE: estimate 86.8, Kotak fill 84.65 -> the 5% trail
sat at 82.45 (2.6% under the fill) and was hit 26 s after entry."""
import os
import sqlite3
import tempfile
import time
from contextlib import closing

import pytest

import kotak_real_fo_orders as kro
import main


@pytest.fixture(autouse=True)
def db(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()


def _v5():
    return next(v for v in main.FNO_MOMO_VARIANTS
                if abs(main._fno_momo_trail(v) - 0.05) < 1e-9 and not v.get("atr_stop_k"))


def _insert(c, est, peak=None):
    c.execute("INSERT INTO real_fo_positions (leg_key, underlying, strategy_tag, kotak_trading_symbol, instrument_token, "
              "exchange_segment, expiry, strike, lot_size, qty, entry_price, entry_order_id, opened_at, day, peak_price, "
              "trail_dist) VALUES ('V6:NIFTY 25850 CE', 'NIFTY', ?, 'NIFTY26D0825850CE', '1', 'nse_fo', '08-Dec-2026', "
              "25850, 65, 130, ?, 'x', ?, '2026-12-07', ?, 4.34)",
              (main.FNO_V6_REAL_TAG_PREFIX + _v5()["tag"], est, time.time() - 20, est if peak is None else peak))
    c.commit()
    return c.execute("SELECT * FROM real_fo_positions").fetchone()


def test_estimate_peak_restarts_from_kotak_fill():
    with closing(main.get_db()) as c:
        row = main._fo_seed_from_kotak_fill(c, _insert(c, 86.8), {"buy_avg": 84.65})
        assert row["entry_price"] == 84.65 and row["peak_price"] == 84.65
        t = main._fo_option_desired_trigger(row, float(row["peak_price"]), 0.0)
        assert t == round(84.65 * 0.95, 4) and t < 82.45  # old trigger 82.45 came off the estimate


def test_real_peak_above_estimate_is_kept():
    with closing(main.get_db()) as c:
        row = main._fo_seed_from_kotak_fill(c, _insert(c, 86.8, peak=90.0), {"buy_avg": 84.65})
        assert row["entry_price"] == 84.65 and row["peak_price"] == 90.0


def test_no_fill_or_same_price_is_a_no_op():
    with closing(main.get_db()) as c:
        r0 = _insert(c, 86.8)
        assert main._fo_seed_from_kotak_fill(c, r0, {"buy_avg": None})["peak_price"] == 86.8
        assert main._fo_seed_from_kotak_fill(c, r0, {})["entry_price"] == 86.8


def test_kotak_state_reports_weighted_buy_avg(monkeypatch):
    class C:
        def positions(self):
            return {"data": [{"trdSym": "S", "flBuyQty": "130", "flSellQty": "0"}]}

        def order_report(self):
            return {"data": [{"trdSym": "S", "trnsTp": "B", "fldQty": "65", "avgPrc": "84.6", "ordSt": "complete"},
                             {"trdSym": "S", "trnsTp": "B", "fldQty": "65", "avgPrc": "84.7", "ordSt": "complete"}]}
    monkeypatch.setattr(kro.kotak_neo, "login", lambda: C())
    st = kro.fetch_kotak_option_state("S")
    assert st["ok"], st
    assert st["buy_avg"] == 84.65
