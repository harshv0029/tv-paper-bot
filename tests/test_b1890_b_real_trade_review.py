"""B-1890 (3)-(6): report-only review of wired strategies and real trades."""
import os
import sys
from types import SimpleNamespace as NS

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import real_trade_review as V  # noqa: E402
import rebuild_real_closed_trades as R  # noqa: E402

import strategy_registry as sr  # noqa: E402


def test_fail_chance():
    be, half = V.fail_chance(1.0, 40.0, 1000)
    assert be == 40.0 and half == 50.0  # PFnet 1.00 is a coin flip
    assert V.fail_chance(1.5, 40.0, 1000)[1] < 10 < V.fail_chance(1.1, 40.0, 1000)[1] < 50 < V.fail_chance(0.8, 40.0, 1000)[1]
    assert V.fail_chance(1.5, 40.0, 40)[1] > V.fail_chance(1.5, 40.0, 4000)[1]  # a short backtest is less certain
    assert V.fail_chance(None, 40.0, 10) is None and V.fail_chance(999.0, 100.0, 3) is None


def _def(n=1000, pf=1.5, win=50.0):
    return NS(asset_class=sr.AssetClass.FUTURES, metrics=NS(pfnet=pf, pfgross=pf * 1.5, win_rate_pct=win, n_trades=n, sum_net_win_pct=None, sum_net_loss_pct=None))


def test_band_flags_only_what_is_outside():
    d = _def()
    b = V.band([0.0], d)
    good = V.band([b["backtest_avg_pct"] + s for s in (3, -3) * 20], d)
    assert good["outside"] == [] and good["verdict"] == "inside"
    bad = V.band([-1.0] * 12, d)
    assert "win count" in bad["outside"] and "only 12 trades" in bad["verdict"]
    assert V.band([1.0], NS(asset_class=d.asset_class, metrics=NS(pfnet=1.5, pfgross=None, win_rate_pct=50.0, n_trades=10))) is None


def test_under_30_trades_is_never_ranked():
    m = lambda n: NS(pfnet=3.0, win_rate_pct=60.0, n_trades=n)  # noqa: E731
    rows = V.wired_rows([NS(name="a", metrics=m(29)), NS(name="b", metrics=m(30)), NS(name="c", metrics=m(99))], {"a", "b"})
    assert [(r["tag"], r["ranked"]) for r in rows] == [("b", "yes"), ("a", "no: under 30 trades")]


def test_bonus_or_split_is_not_counted_as_a_loss():
    import main
    r = {"src_table": "real_positions_swing", "direction": "long", "strategy_tag": "x", "kotak_trading_symbol": "TECHM-EQ", "qty": 1,
         "entry_price": 1847.6, "exit_price": 882.25, "source": "log"}
    R.effect(main, [r])
    assert r["net_ret_pct"] is None and r["status"] == "unpriced" and "bonus or split" in r["note"]


def test_journal_uses_the_stop_placed_after_the_entry():
    ev = [{"ts": t, "symbol": "A.NS", "leg": "sl", "event": "placed", "new_state": f"resting SELL trigger Rs{p}"} for t, p in ((50, 80.0), (160, 95.0), (9000, 99.0))]
    row = {"exit_day": "2026-12-17", "symbol": "A.NS", "direction": "long", "qty": 1, "entry_price": 100.0, "exit_price": 90.0, "opened_ts": 100.0, "exit_ts": 7300.0,
           "strategy_tag": "x", "registry_name": None, "net_ret_pct": -10.8}
    j = V.journal([row], V.planned_stops(ev), None)[0]
    assert j["planned_stop"] == 95.0 and j["result_r"] == -2.0 and "more than the planned 1R" in V.note(j) and j["held_hrs_clock"] == pytest.approx(2.0)


def test_report_only():
    src = open(os.path.join(ROOT, "main.py")).read() + open(os.path.join(ROOT, "strategy_registry.py")).read()
    assert "real_trade_review" not in src
