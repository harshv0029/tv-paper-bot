"""B-1872 (user 2026-12-04): View 7 daily net P&L sorts on every column; View 6 entry rejects at the bottom;
no India VIX cell in View 6's top-5 grid (the VIX chart stays)."""
import re

V6 = open("static/trade-view6.html").read()
V7 = open("static/trade-view7.html").read()


def test_view7_every_matrix_column_sortable():
    m = V7[V7.index("function matrix("):V7.index("async function loadReal(")]
    head = m[m.index("tb.tHead.innerHTML"):m.index("tb.tBodies[0]")]
    assert "<th>" not in head  # every header goes through th(key, label)
    for k in ("roll", "viable", "rank", "n", "held", "total", "cw", "mincap", "maxcap", "pnl", "skip", '"d:" + d'):
        assert k in head
    assert 'k.startsWith("d:")' in m


def test_view6_rejects_after_daily_matrix_and_vix_chart_kept():
    assert V6.index("B-1822: entry rejects per index") > V6.index('id="dmatrix"')
    assert V6.index("B-1822: entry rejects per index") > V6.rindex("refresh();")
    assert 'id="vixsvg"' in V6 and "loadVix" in V6
    assert not re.search(r'getElementById\("indices"\)\.innerHTML = `<div[^`]*India VIX', V6)


def test_b1873_daily_matrix_first_column_sticky():
    for page, sel in ((V6, "#mtable"), (V7, "#matrix")):
        assert f"{sel} th:first-child,{sel} td:first-child{{position:sticky;left:0;" in page


def test_b1874_view7_positions_capital_column():
    assert "Capital required ₹</th>" in V7 and V7.count("r.capital_inr == null") == 2
