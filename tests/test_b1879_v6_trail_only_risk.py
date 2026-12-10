"""B-1879 (user 2026-12-04 "Count only the trailing stop (5%) as the risk"): the 11:14 IST NIFTY 25950 CE View 6
entry (1 lot 65 x Rs100, trail 5%) was skipped as 1-lot risk Rs650 (5% trail + 5% SL-limit offset) > loss budget
Rs482.96. View 6 now counts the trail only (Rs325), which fits; other F&O paths keep the offset."""
import os
import tempfile
from contextlib import closing

import pytest

import main
import kotak_real_fo_orders
import nse_fo_chain

CONTRACT = {"underlying": "NIFTY", "right": "call", "expiry": "2026-12-08", "strike": 25950.0, "premium": 100.0,
            "kotak_trading_symbol": "NIFTY25950CE", "instrument_token": "1", "exchange_segment": "nse_fo",
            "lot_size": 65}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "_option_pool_allows", lambda tag, *_a, **_k: True)
    monkeypatch.setattr(nse_fo_chain, "fetch_option_liquidity", lambda c: {})
    monkeypatch.setattr(kotak_real_fo_orders, "option_entry_sl_placeable", lambda *a, **k: (True, ""))
    monkeypatch.setattr(main, "_day_open_capital_inr", lambda conn: 24148.24)
    monkeypatch.setattr(main, "_real_fo_today_spent_inr", lambda conn: 0.0)
    monkeypatch.setattr(main, "_real_loss_budget",
                        lambda conn: {"ok": True, "real_pnl_today": 32.93, "cap_inr": 482.96, "detail": ""})
    monkeypatch.setattr(kotak_real_fo_orders, "check_margin_affordable",
                        lambda **k: {"ok": False, "detail": "stop here", "qty": k.get("quantity")})


def _buy(**kw):
    with closing(main.get_db()) as c:
        main._real_fo_buy_contract(c, "V6:NIFTY 25950 CE 08-Dec-2026", "NIFTY", dict(CONTRACT), "t", "single_leg_v6:t",
                                   "test", trail_dist=5.0, budget_inr=12074.12, **kw)
        c.commit()
        return c.execute("SELECT status, detail FROM real_fo_trades ORDER BY rowid").fetchall()


def test_view6_trail_only_risk_fits_budget():
    rows = _buy(risk_pct=5.0, risk_pct_exact=True)
    assert [r[0] for r in rows] == ["skipped_margin_unaffordable"]  # passed the loss-budget gate


def test_old_rule_still_applies_without_exact():
    rows = _buy(risk_pct=10.0)
    assert rows[0][0] == "skipped_entry_risk_over_loss_budget" and "Rs650.00" in rows[0][1]
