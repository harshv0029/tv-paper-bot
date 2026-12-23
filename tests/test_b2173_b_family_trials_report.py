"""B-1890 (1): trials per family and the deflated Sharpe ratio, report only, never approximated."""
import math
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import family_trials_report as f  # noqa: E402


def test_formula_matches_the_published_example():
    # Bailey & Lopez de Prado (2014): SR 2.5 a year, 1,250 days, skew -3, kurtosis 10, V 1/2 a year: N=100 -> 0.9004, N=46 -> 0.9505
    sr, v = 2.5 / math.sqrt(250), 0.5 / 250
    assert f.deflated_sharpe(sr, 1250, -3, 10, v, 100) == pytest.approx(0.9004, abs=2e-4)
    assert f.deflated_sharpe(sr, 1250, -3, 10, v, 46) == pytest.approx(0.9505, abs=6e-4)


def _s(name, pf, n, **k):
    return NS(name=name, metrics=NS(pfnet=pf, n_trades=n, **k))


def test_missing_inputs_are_reported_not_estimated():
    rows = f.report([_s("fam__a__long__1d__p1__v1", 1.4, 100), _s("fam__a__long__1d__p2__v1", 9.0, 5)])
    assert rows[0]["variants_tried"] == 2 and rows[0]["best_pfnet"] == 1.4  # 5 trades are never ranked
    assert rows[0]["dsr"] is None and "1 of 1 variants lack ret_mean_pct" in rows[0]["dsr_status"]


def test_dsr_given_once_the_run_stores_the_moments():
    k = dict(ret_std_pct=2.0, ret_skew=0.0, ret_kurt=3.0)
    rows = f.report([_s("fam__a__long__1d__p1__v1", 1.4, 400, ret_mean_pct=0.4, **k),
                     _s("fam__a__long__1d__p2__v1", 0.9, 400, ret_mean_pct=-0.1, **k)])
    assert rows[0]["dsr_status"] == "ok" and 0 < rows[0]["dsr"] < 1


def test_not_used_by_the_bot():
    root = Path(__file__).resolve().parent.parent
    assert "family_trials_report" not in (root / "main.py").read_text() + (root / "strategy_registry.py").read_text()
