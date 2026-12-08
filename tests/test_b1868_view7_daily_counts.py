"""B-1868 (user 2026-12-04): View 7 daily net P&L table shows trades/wins per IST day like View 6, and stays paper-only."""
import inspect

import main


def test_view7_day_cells_show_trades_and_wins():
    s = open("static/trade-view7.html").read()
    assert "${x.n}t ${x.wins}w" in s and "no trade that day" in s and '"<br>today"' in s
    assert "days.map(d => cell(v, d))" in s


def test_backend_daily_has_counts_and_no_real_path():
    src = inspect.getsource(main._fno_ml_variants)
    assert '"n": 0, "wins": 0' in src
    import fno_multileg
    assert "There is no real-order path for View 7" in inspect.getsource(fno_multileg)


def test_b1917_view7_days_continuous_from_day_one():
    import main
    src = open("static/trade-view7.html").read()
    assert "LASTP.first_day" in src and "getUTCDay() % 6" in src
    assert '"first_day": first_day' in open(main.__file__).read()
    assert "first_day" in main.fno_ml_paper(limit=1)
