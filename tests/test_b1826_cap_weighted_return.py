"""B-1826 (user 2026-12-02 "Yes"): capital-weighted return = Profit INR / total 1-lot capital, same sign as Profit INR."""
import os

import main


def test_sign_follows_inr_profit():
    # variant 36 shape: +0.95% equal-weight avg but INR negative (losses on big MIDCPNIFTY lots)
    trades = [(33174, -5.8), (37026, -3.52), (27276, -3.79), (30258, 0.17), (13189, 12.84), (33650, 3.46),
              (6244, 10.01), (7094, -5.8)]
    pnl = sum(c * p / 100 for c, p in trades)
    cap = sum(c for c, _ in trades)
    cw = main._fno_cap_weighted_pct(pnl, cap)
    assert pnl < 0 and cw < 0 and sum(p for _, p in trades) / len(trades) > 0
    assert abs(cw - pnl / cap * 100) < 1e-3


def test_none_without_capital():
    assert main._fno_cap_weighted_pct(0.0, 0.0) is None


def test_pages_show_column():
    for v in (6, 7):
        h = open(os.path.join(os.path.dirname(__file__), "..", "static", f"trade-view{v}.html")).read()
        assert "Capital-weighted return" in h and "cap_weighted_pct" in h
