"""B-2343 to B-2346 (B-2022 daily discovery, 1-Jan-2027): the days after one sector falls far more than NIFTY. Paper only."""
import datetime as dt
import json

import numpy as np
import pandas as pd
import pytest

import fno_iv_families as F
import fno_iv_paper as ivp
import main
import oi_washout as W
import strategy_registry as sr
from tests.test_b2079_iv_paper import chain, ml_rows
from tests.test_b2079_iv_paper import env as iv_env  # noqa: F401
from tests.test_b2123_oi_washout import SIG, env, step  # noqa: F401

DAYS = pd.bdate_range(end="2026-12-08", periods=150)
SYMS = [s for v in W.SHOCK_SECTORS.values() for s in v.split()]
ROWS = {s: {"sym": s, "close": 100.0, "atr": 2.0} for s in SYMS}
IDX = {"sym": "BANKNIFTY", "close": 60000.0, "atr": 700.0}


def cash(falls):
    """Every sector wobbles by about 1% a day against a flat NIFTY; falls = {(sector, sessions ago): percent}."""
    rng, out = np.random.default_rng(1), []
    for name, v in W.SHOCK_SECTORS.items():
        mv = rng.choice([-.01, .01], len(DAYS))
        mv[-8:] = .001
        for (n, ago), pct in falls.items():
            if n == name:
                mv[-1 - ago] = -pct / 100
        px = 100 * np.cumprod(1 + mv)
        out += [pd.DataFrame({"sym": s, "ts": DAYS, "c": px, "adj": px}) for s in v.split()]
    return pd.concat(out)


NIFTY = pd.Series(25000.0, DAYS)


def shocked(falls, **k):
    r = W.shock_lists(ROWS, cash(falls), k.get("nifty", NIFTY), DAYS[-1], IDX)
    return {s["sym"] for s in r["shock_long"]}, r["shock_index"]


def test_only_the_fallen_sector_is_listed_and_only_once():
    got, ix = shocked({("metals", 0): 3.0})
    assert got == set(W.SHOCK_SECTORS["metals"].split()) and ix[0]["sym"] == "BANKNIFTY" and "metals" in ix[0]["why"]
    assert shocked({("metals", 0): 2.0}) == (set(), [])                                  # two standard deviations are not enough
    assert shocked({("metals", 0): 3.0, ("metals", 3): 3.0}) == (set(), [])              # its second shock in 5 sessions
    assert shocked({("metals", 0): 3.0, ("gold", 3): 3.0})[0] == set(W.SHOCK_SECTORS["metals"].split())
    assert shocked({("metals", 0): 3.0}, nifty=NIFTY[:-1]) == (set(), [])                # no NIFTY close of that day
    down = NIFTY.copy()
    down.iloc[-1] *= .97
    assert shocked({("metals", 0): 3.0}, nifty=down)[0] == set()                         # the whole market fell as much


def test_members_are_bought_for_ten_days(env):  # noqa: F811
    env["list"] = {"signal_date": "2026-12-08", "signals": [], "shock_long": [dict(SIG, why="metals fell")]}
    r = step(9)
    assert r["tag"] == W.TAG_SHOCK and r["direction"] == "long" and W.RULES[r["tag"]]["hold"] == 10 and W.RULES[r["tag"]]["be"] is None


def test_banknifty_needs_its_put(env, monkeypatch):  # noqa: F811
    asked = []
    monkeypatch.setattr(W, "_hedge_leg", lambda m, u, side, rule, px, *a: asked.append((side, rule["hedge"], rule["hold"])) or (None, None))
    env["list"] = {"signal_date": "2026-12-08", "signals": [], "shock_index": [dict(SIG, why="sector shock: metals")]}
    assert step(9) is None and asked == [(1, 0.0, 10)]
    assert next(v for v in W.VARIANTS if v["tag"] == W.TAG_SHOCK_IDX) == {"view": 9, "tag": W.TAG_SHOCK_IDX, "hedge": 0.0}


@pytest.mark.parametrize("shock", [None, False, True])
def test_call_and_call_spread_open_only_after_a_shock(iv_env, monkeypatch, shock):  # noqa: F811
    now = dt.datetime(2026, 12, 23, 9, 33)
    bars = [(dt.datetime(2026, 12, 22, 9, 15) + dt.timedelta(minutes=15 * i), 26050., 26060., 26040., 26050.) for i in range(25)]
    bars += [(dt.datetime(2026, 12, 23, 9, 15), 26050., 26060., 26040., 26050.)]
    monkeypatch.setattr(ivp, "bars", lambda m, u, tf, n: bars if tf == "15m" else [])
    monkeypatch.setattr(ivp, "live_px", lambda m, u, ts: 26050.0)
    monkeypatch.setattr(main, "_fno_ml_chains", lambda ts: chain())
    monkeypatch.setattr(W, "shock_today", lambda *a: shock)
    real = []
    monkeypatch.setattr(main, "_real_fo_buy_contract", lambda *a, **k: real.append(a))
    v6 = next(v for v in main.FNO_MOMO_ALL_VARIANTS if v["tag"] == F.V6_SHOCK[0]["tag"])
    with main.closing(main.get_db()) as c:
        ivp.view7_enter(main, c, {}, now, now.timestamp())
        a = ivp.view6_step(main, c, v6, {}, now, now.timestamp())
        r = [x for x in ml_rows(c) if x["tag"] == F.V7_SHOCK[0]["tag"]]
    if not shock:
        assert not a and not r
        return
    assert [(x["strike"], x["option_type"], x["side"]) for x in json.loads(r[0]["legs"])] == [(26050.0, "CE", 1), (26300.0, "CE", -1)]
    assert len(a) == 1 and a[0]["contract"].endswith("26050 CE") and not real


def test_the_call_stays_paper_and_all_four_are_registered():
    tag = F.V6_SHOCK[0]["tag"]
    assert main._fno_v6_parked(tag) and tag in main.FNO_V6_PARKED_TAGS and tag not in main.FNO_V6_BACKTEST_JUDGED
    d = {x.name: x for x in sr.REGISTRY}
    for t in (W.TAG_SHOCK, W.TAG_SHOCK_IDX, tag, F.V7_SHOCK[0]["tag"]):
        assert d[t].metrics.pfnet > 1 and d[t].metrics.n_trades >= 30 and "ACTIVE paper plan" in d[t].notes and d[t].entry_fn is None
