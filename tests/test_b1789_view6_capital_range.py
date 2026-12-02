"""B-1789 (user 2026-12-01): View 6 daily matrix columns 2-3 = min / max capital (1 lot x entry premium) per variant,
over every trade it ever took."""
import pathlib
import main
from tests.test_fno_momo_paper_b1676 import db  # noqa: F401 (autouse temp DB)


def _ins(conn, tag, day, entry, und, status="closed"):
    conn.execute("INSERT INTO fno_momo_paper_trades (tag, day, status, contract, underlying, option_type, opened_ts, "
                 "entry_price, peak_price, stop_price, net_pct, close_reason) VALUES (?, ?, ?, 'X CE', ?, 'CE', 1.0, "
                 "?, ?, ?, 1.0, 'trailing_sl')", (tag, day, status, und, entry, entry, entry))


def test_min_max_capital_all_trades(db, monkeypatch):  # noqa: F811
    lots = {"NIFTY": 75, "BANKNIFTY": 35, "SENSEX": None}
    monkeypatch.setattr(main, "_fno_lot_size_cached", lambda u, **k: lots.get(u))
    tags = [v["tag"] for v in main.FNO_MOMO_ALL_VARIANTS]
    a, other = tags[0], tags[1]
    with main.closing(main.get_db()) as conn:
        _ins(conn, a, "2026-11-20", 100.0, "NIFTY")          # 7,500
        _ins(conn, a, "2026-11-27", 400.0, "BANKNIFTY")      # 14,000
        _ins(conn, a, "2026-12-01", 50.0, "NIFTY", "open")   # 3,750 (open trades count too)
        _ins(conn, a, "2026-12-01", 900.0, "SENSEX")         # lot unknown: skipped
        conn.commit()
    v = main.fno_momo_paper()["variants"]
    assert v[a]["min_capital_inr"] == 3750.0 and v[a]["max_capital_inr"] == 14000.0
    # closed: 7,500 x 1% + 14,000 x 1% = 215; open trade and unknown-lot trade not counted
    assert v[a]["net_pnl_inr"] == 215.0 and v[other]["net_pnl_inr"] == 0.0
    assert v[other]["min_capital_inr"] is None and v[other]["max_capital_inr"] is None


def test_matrix_columns_2_and_3():
    h = pathlib.Path("static/trade-view6.html").read_text()
    head = h[h.index("<th>Variant</th>"):h.index("Avg return/trade</th>")]
    assert head.index("Min capital required") < head.index("Max capital required")
    assert "inr(v.min_capital_inr)}${inr(v.max_capital_inr)}" in h
    assert head.index("Max capital required") < head.index("Profit (INR)") and "v.net_pnl_inr" in h
