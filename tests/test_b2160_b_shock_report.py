"""B-2160: the shock report's rupees, bets and missing stops."""
import json
import sys

import numpy as np
import pytest

sys.path.insert(0, "scripts")
import shock_report as S  # noqa: E402

P = [{"symbol": "A.NS", "side": "long", "qty": 10, "entry_price": 90, "current_price": 100, "kotak_sl_trigger": 95, "strategy_stop": 94},
     {"symbol": "B.NS", "side": "short", "qty": 5, "entry_price": 200, "current_price": 200, "kotak_sl_trigger": None, "strategy_stop": 210},
     {"symbol": "C.NS", "side": "long", "qty": 1, "entry_price": 50, "current_price": None, "kotak_sl_trigger": None, "strategy_stop": None}]


def test_losses():
    assert [S.loss(p) for p in P] == [-50, -50, 0]
    assert [S.loss(p, 0.10) for p in P] == pytest.approx([10 * (85.5 - 100), 5 * (200 - 231), -5])


def test_bets_use_the_side_held():
    a = np.random.default_rng(1).normal(size=60)
    r = {"A.NS": a, "B.NS": -a, "C.NS": a[::-1]}
    assert S.bets(P, r) == [["A.NS", "B.NS"], ["C.NS"]]  # long A and short B (its mirror) are one bet
    assert len(S.bets(P, {"A.NS": a, "B.NS": a})) == 3
    text = S.report(P, {"A.NS": a, "B.NS": -a}, 10000)
    assert "Rs -100 (-1.0% of Rs 10,000)" in text and "NO STOP, counted from the last price: C.NS" in text and "Separate bets: 2" in text
    assert "no daily candles, counted alone: C.NS" in text


def test_reads_a_diag_log(tmp_path):
    f = tmp_path / "x.log"
    f.write_text("run ok\nbody: " + json.dumps({"positions": P, "note": "x"}) + "\nmore")
    assert S.read(str(f)) == P and S.report([], {}) == "No real position is open."
    f.write_text("503")
    with pytest.raises(SystemExit):
        S.read(str(f))


def test_the_bot_never_reads_it():
    assert "shock_report" not in open("main.py").read()
