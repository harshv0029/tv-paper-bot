"""B-1773: View 6 daily net P&L matrix (variants x IST days) served by /fno-momo-paper."""
import pathlib
import main
from tests.test_fno_momo_paper_b1676 import db  # noqa: F401 (autouse temp DB)


def _ins(conn, tag, day, net, reason="trailing_sl"):
    conn.execute("INSERT INTO fno_momo_paper_trades (tag, day, status, contract, underlying, option_type, opened_ts, "
                 "entry_price, peak_price, stop_price, net_pct, close_reason) VALUES (?, ?, 'closed', 'NIFTY X CE', "
                 "'NIFTY', 'CE', 1.0, 100, 101, 99, ?, ?)", (tag, day, net, reason))


def test_daily_matrix_per_variant(db):  # noqa: F811
    tags = [v["tag"] for v in main.FNO_MOMO_ALL_VARIANTS]  # the autouse fixture narrows FNO_MOMO_VARIANTS
    a, b, other = tags[0], tags[-1], tags[1]
    with main.closing(main.get_db()) as conn:
        _ins(conn, a, "2026-11-27", 5.0)
        _ins(conn, a, "2026-11-27", -2.0)
        _ins(conn, a, "2026-11-30", 3.5)
        _ins(conn, a, "2026-11-30", 50.0, main.FNO_STALE_EXIT_REASON)  # frozen quote: left out
        _ins(conn, b, "2026-11-30", -1.25)
        conn.commit()
    v = main.fno_momo_paper()["variants"]
    assert v[a]["daily"] == {"2026-11-27": {"net_pct": 3.0, "n": 2, "wins": 1},
                             "2026-11-30": {"net_pct": 3.5, "n": 1, "wins": 1}}
    assert v[a]["first_day"] == "2026-11-27" and v[b]["first_day"] == "2026-11-30"
    assert v[b]["daily"]["2026-11-30"]["net_pct"] == -1.25
    assert v[other]["daily"] == {} and v[other]["first_day"] is None


def test_page_renders_matrix_at_bottom():
    h = pathlib.Path("static/trade-view6.html").read_text()
    assert 'id="dmatrix"' in h and "function matrix(j)" in h and "matrix(j);" in h
    assert h.index('id="dmatrix"') > h.index('id="indices"')

