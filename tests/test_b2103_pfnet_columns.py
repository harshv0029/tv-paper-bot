"""B-2103 (user 2026-12-22 "Add pfnet column in view 5,6,7,8,9 ... overall pfnet, not today's"): every variant table has a
PFnet column read from the all-time figure, never from one day."""
import os

import main

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(n):
    return open(os.path.join(ROOT, "static", f"trade-view{n}.html"), encoding="utf-8").read()


def _r(tag, pnl, status="closed"):
    return {"tag": tag, "direction": "long", "status": status, "pnl_pct": pnl}


def test_news_variant_pfnet_is_overall_net_wins_over_net_losses():
    s = {x["tag"]: x for x in main._news_variant_stats(
        [_r("a", 3.0), _r("a", 1.0), _r("a", -2.0), _r("a", None, "open"), _r("b", 1.0), _r("c", None, "open")])}
    assert s["a"]["pf_net"] == 2.0 and s["a"]["closed"] == 3
    assert s["b"]["pf_net"] is None and s["c"]["pf_net"] is None  # no losing trade: not computable, never infinity


def test_view5_stats_read_every_variant_row_not_the_newest_rows():
    src = open(os.path.join(ROOT, "main.py"), encoding="utf-8").read()
    assert "SELECT tag, direction, status, pnl_pct, opened_ts, close_ts FROM news_paper_variants\")" in src
    assert "_news_variant_stats(vtrades)" not in src


def test_every_view_has_the_overall_pfnet_column():
    for n in (5, 6, 7, 8, 9):
        s = _src(n)
        assert "PFnet" in s and "pf_net" in s and "Overall PFnet since the variant started" in s, n
    for n in (8, 9):
        assert "PF net" not in _src(n) and "sum(r=>r.gw)/sum(r=>r.gl)" in _src(n)
