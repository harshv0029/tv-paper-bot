"""B-2360 to B-2364 (user 2027-01-01, books 17 to 25): View 7's fifteen cells of books 17 and 19, View 8's four candle rules of book 24. Paper only."""
import datetime as dt

import pandas as pd
import pytest

import fno_book_paper as B
import fno_multileg as fml
import main
import oi_washout as W
from tests.test_b2123_oi_washout import SIG, env, step  # noqa: F401
from tests.test_b2352_books import VAR, k, legs, row, run  # noqa: F401

NEW = [x for x in VAR if VAR[x]["shape"] in ("put05", "put1", "jade", "covcallitm", "callspreadput", "callratioput", "futput", "riskrev")]
RULE = {v[0]: t for t, v in W.SETUP_RULES.items()}


def test_every_new_cell_has_a_stop_and_numbers():
    assert len(NEW) == 15
    for x in NEW:
        d = main._registry_entry(VAR[x]["tag"])
        assert VAR[x]["sl"] and "stop at a loss" in d.notes and "fo_book_real.py inside every limit" in d.notes and d.metrics.pfnet > 1 and "B-2360" in d.evidence
        assert B.daily_exit(VAR[x], {"base": 100.0, "sessions": 20}, -100 * VAR[x]["sl"], 1).startswith("stop_")


def test_two_percent_week():
    c = [100.0] * 60
    f = lambda spot: [B.state_of(c, spot, 6, 100, 30)[x] for x in ("pop5", "dip5")]  # noqa: E731
    assert f(102.1) == [True, False] and f(101.9) == [False, False] and f(97.9) == [False, True]
    c[-5] = 102.0                                                    # five sessions back, today included
    assert B.state_of(c, 102.1, 6, 100, 30)["pop5"] is False


@pytest.mark.parametrize("last,on,off", [(24500.0, "pop5", "dip5"), (26200.0, "dip5", "pop5")])
def test_cells_open_only_after_such_a_week(k, last, on, off):  # noqa: F811
    k["closes"][-5:] = [last] * 5
    run(k)
    assert all(row(x) for x in NEW if VAR[x]["filter"] == on) and not any(row(x) for x in NEW if VAR[x]["filter"] == off)
    x = next(x for x in NEW if VAR[x]["filter"] == off)
    assert main._FNO_ML_STATE[VAR[x]["tag"]]["last_skip"] == f"NIFTY {B.WHY_NOT[off]}"


def test_shapes(k):  # noqa: F811
    k["closes"][-5:] = [24500.0] * 5
    run(k)
    sides = lambda x: [g[:2] for g in legs(x)]  # noqa: E731
    assert sides("put15pop") == [(-1, "PE")] and sides("jade15pop") == [(-1, "PE"), (-1, "CE"), (1, "CE")] and sides("futput30") == [(1, "FUT"), (1, "PE")]
    assert sides("callratioput4") == [(1, "CE"), (-2, "CE"), (-1, "PE")] and legs("put15pop")[0][2] < legs("put05_15pop")[0][2] < 25300
    assert sides("covcallitm30") == [(1, "FUT"), (-1, "CE")] and legs("covcallitm30")[1][2] < 25300
    assert all(row(x)["capital_pts"] > 0 for x in NEW if row(x))


def test_a_sold_put_is_stopped_at_the_daily_check(k):  # noqa: F811
    k["closes"][-5:] = [24500.0] * 5
    run(k)
    k["spot"] = 24300.0
    run(k, dt.datetime(2027, 1, 1, 15, 1))
    assert row("put05_15pop")["close_reason"] == "stop_100pct" and row("put05_15pop")["net_pts"] < 0


# ------------------------------------------------------------------------------------------------------------------ View 8
def bars(last, slope=0.0, n=70):
    d = pd.bdate_range(end="2026-12-08", periods=n)
    base = [(100 - slope * i, 101 - slope * i, 99 - slope * i, 100 - slope * i) for i in range(n - len(last))]
    return pd.DataFrame([dict(sym="BEL", ts=t, o=o, h=h, l=lo, c=c, adj=c) for t, (o, h, lo, c) in zip(d, base + list(last))])


def listed(last, **kw):
    r = W.setup_lists({"BEL": {"sym": "BEL", "close": 100.0, "atr": 2.0}}, bars(last, **kw), "2026-12-08")
    return {x for x, v in r.items() if v}


def test_rejection_days():
    assert listed([(100, 100.3, 96, 100.1)]) == {"rejection_long"}
    assert listed([(97, 100.3, 96, 100.1)]) == set() and listed([(100, 100.1, 99.5, 100.05)]) == set()      # opened low; a narrow day
    f = 100 - .2 * 69
    assert listed([(f, f + 4, f - .3, f - .1)], slope=.2) == {"rejection_short"} and listed([(114, 118, 113.7, 113.9)], slope=-.2) == set()  # only in a falling share
    assert listed([(100, 100.3, 96, 100.1)], n=50) == set()                                                # too few days to judge


def test_failed_new_low():
    f = 100 - .2 * 64                                                # old low 99 - .2 x 63 = 86.4 five days ago, its range 2
    tail = [(f, f + 1, f - .5, f)] * 4 + [(f, f + .2, 86.0, f - .5), (f, f + 1, f - .6, f + .8)]
    assert 86.0 < 99 - .2 * 63 and listed(tail, slope=.2) == {"newlow_long"}
    deep = tail[:4] + [(f, f + .2, 83.0, f - .5), (f, f + 1, f - .6, f + .8)]
    assert "newlow_long" not in listed(deep, slope=.2) # fell through the zone
    up = [(o + 40, h + 40, lo + 40, c + 40) for o, h, lo, c in tail]
    assert "newlow_long" not in listed(up, slope=-.2)                 # not a falling share


def test_popgun():
    f = 100 - .2 * 66
    setup = [(f, f + 2, f - 2, f), (f, f + 1, f - 1, f), (f, f + 2.5, f - 2.5, f - 1)]
    assert listed(setup + [(f - 1, f, f - 3.2, f - 3)], slope=.2) == {"popgun_short"}
    assert listed(setup + [(f - 1, f, f - 2.4, f - 2)], slope=.2) == set()                                   # not closed below the outside day


def test_rules_trade_their_lists(env):  # noqa: F811
    for key in ("rejection_short", "popgun_short", "rejection_long", "newlow_long"):
        v = next(v for v in W.VARIANTS if v["tag"] == RULE[key])
        d = main._registry_entry(v["tag"])
        assert v["view"] == 8 and W.RULES[v["tag"]]["key"] == key and d.metrics.pfnet > 1 and f"__{key.split('_')[1]}__" in v["tag"]
    env["list"] = {"signal_date": "2026-12-08", "signals": [], "rejection_short": [dict(SIG)]}
    r = step(9)
    assert r["tag"] == RULE["rejection_short"] and r["direction"] == "short"
    env["px"]["F1"] = 392.4                                           # 3 x 0.5 x ATR 5 below 400
    assert step(10)["close_reason"] == "target_3r"


def test_newlow_target(env):  # noqa: F811
    env["list"] = {"signal_date": "2026-12-08", "signals": [], "newlow_long": [dict(SIG)]}
    assert step(9)["direction"] == "long"
    env["px"]["F1"] = 430.5                                           # 1.5 x 4 x ATR 5 above 400
    assert step(10)["close_reason"] == "target_1.5r" and len(fml.VARIANTS) == len(fml.BY_TAG)
