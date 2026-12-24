"""B-2194: combinations of proven entries and filters on futures, PAPER ONLY (Views 8 and 9). Every trade has its stop from entry."""
import datetime as dt
import json

import numpy as np
import pandas as pd
import pytest

import fut_combos as FC
import kotak_fo_candle_feed
import main
import oi_washout as W
from scripts import oi_washout_signals as G
from tests.test_b2123_oi_washout import env, reasons, step  # noqa: F401

LONG = "washout__vixlo14_mr__long__1d__atr4d0_exitfixed_fb2194_hold20__v1"
SHORT = "roll10__oiup5_mr__short__1d__atr4d0_exitfixed_fb2194_hold20__v1"
BARE, HEDGED = ("idxbrk20__none_%s__long__1d__atr1d5_exitclose_fb2194_hold3__v1" % h for h in ("none", "atm"))


def only(e, key, atr=5.0, **k):
    e["list"].update(signals=[], combos={key: [dict({"sym": "BEL", "close": 400.0, "atr": atr, "why": "first close beyond the 20-day range"}, **k)]})


def test_every_rule_has_a_stop_a_time_exit_and_no_target():
    assert len(FC.RULES) == 34 and {r["view"] for r in FC.RULES.values()} == {8, 9}
    for t, r in FC.RULES.items():
        p = t.split("__")
        assert r["atr_k"] > 0 and r["hold"] in (3, 20) and r["side"] == (1 if p[2] == "long" else -1), t
        assert p[4].startswith(f"atr{str(r['atr_k']).replace('.', 'd')}_") and f"_hold{r['hold']}" in p[4], t
        assert (r["hedge"] is not None) == (r["view"] == 9)
    assert set(FC.RULES) < set(W.RULES) and len(W.VARIANTS) == len(W.RULES)


def test_long_combination_opens_with_its_stop_and_is_stopped(env):  # noqa: F811
    only(env, "washout|vixlo14|long")
    r = step(9)
    assert (r["tag"], r["view"], r["direction"]) == (LONG, 8, "long") and json.loads(r["state"])["risk"] == 20.0 and "stop 380.00" in r["open_reason"]
    env["px"]["F1"] = 379.0
    assert step(9, 12)["close_reason"] == "stop_4atr"


def test_short_combination_is_the_mirror(env):  # noqa: F811
    only(env, "roll10|oiup5|short")
    r = step(9)
    assert (r["tag"], r["direction"]) == (SHORT, "short") and "stop 420.00" in r["open_reason"]
    env["px"]["F1"] = 381.0
    assert step(9, 12)["status"] == "open"
    env["px"]["F1"] = 420.5
    r = step(9, 13)
    assert r["close_reason"] == "stop_4atr" and r["gross_inr"] == -2050.0


def test_out_after_its_own_number_of_days(env, monkeypatch):  # noqa: F811
    only(env, "washout|vixlo14|long")
    step(9)
    monkeypatch.setattr(W, "held_days", lambda m, first, today: 19)
    assert step(10, 15, 21)["status"] == "open"
    monkeypatch.setattr(W, "held_days", lambda m, first, today: 20)
    assert step(10, 15, 22)["close_reason"] == "time_20d"


def _feed(monkeypatch, strike=400.0, expiry="2026-12-29", token="P1"):
    monkeypatch.setattr(kotak_fo_candle_feed, "get_cached_fo_universe", lambda: {("nse_fo", token): {
        "underlying": "BEL", "kind": "option", "right": "put", "strike": strike, "expiry": expiry, "kotak_trading_symbol": "BELPUT"}})


def test_hedged_combination_buys_its_put_with_the_future(env, monkeypatch):  # noqa: F811
    _feed(monkeypatch)
    env["px"]["P1"] = 8.0
    only(env, "idx|none|long")
    step(9)
    with main.closing(main.get_db()) as c:
        rows = {r["tag"]: dict(r) for r in c.execute("SELECT * FROM fno_fut_paper_trades")}
    assert {t for t in rows} == {BARE, HEDGED}  # 2% and 5% strikes are not in the feed: skipped with a reason
    assert reasons().count("skipped_no_hedge_leg") == 2
    h = rows[HEDGED]
    assert (h["view"], h["opt_right"], h["opt_strike"], h["opt_entry"]) == (9, "put", 400.0, 8.0) and json.loads(h["state"])["risk"] == 7.5
    env["px"].update(F1=392.0, P1=12.0)
    step(9, 12)
    with main.closing(main.get_db()) as c:
        got = {r["tag"]: dict(r) for r in c.execute("SELECT * FROM fno_fut_paper_trades")}
    assert all(r["close_reason"] == "stop_1.5atr" for r in got.values())
    assert got[HEDGED]["gross_inr"] == -400.0 and got[BARE]["gross_inr"] == -800.0


def test_no_hedge_price_no_hedged_trade(env, monkeypatch):  # noqa: F811
    _feed(monkeypatch)
    only(env, "idx|none|long")
    assert step(9)["tag"] == BARE and reasons().count("skipped_no_hedge_leg") == 3


def test_the_hedge_expiry_closes_both_legs(env, monkeypatch):  # noqa: F811
    _feed(monkeypatch, expiry="2026-12-15")
    env["px"]["P1"] = 8.0
    only(env, "idx|none|long")
    monkeypatch.setattr(W, "held_days", lambda m, first, today: 1)
    step(9)
    step(15, 15, 16)
    with main.closing(main.get_db()) as c:
        got = {r["tag"]: r["close_reason"] for r in c.execute("SELECT tag, close_reason FROM fno_fut_paper_trades")}
    assert got[HEDGED] == "hedge_expiry" and got[BARE] is None


def test_open_combinations_are_marked_every_half_hour(env):  # noqa: F811
    only(env, "washout|vixlo14|long")
    step(9)
    env["px"]["F1"] = 405.0
    assert step(9, 9, 30)["fut_last"] == 400.0 and step(9, 9, 52)["fut_last"] == 405.0


# ---------------------------------------------------------------- the evening list
def _series(n=130, last=(1, 1)):
    d = pd.bdate_range("2026-03-02", periods=n)
    out = {}
    for j, s in enumerate(("AAA", "BBB", "CCC")):
        c = 100 + np.sin(np.arange(n) / 3 + j)
        c[-1] = 110.0 if s == "AAA" else c[-1]
        out[s] = pd.DataFrame({"date": d, "o": c, "h": c + 0.5, "l": c - 0.5, "c": c, "vol": 1000.0, "oi": 5000.0, "raw": 4 * c, "bad": False,
                               "s1": 4 * c, "s2": 4 * c * (1.002 + j / 1000), "e1": d + pd.Timedelta(days=10), "e2": d + pd.Timedelta(days=38)})
    return out, d


def test_todays_list_names_the_rule_and_its_own_price():
    ser, d = _series()
    n, v = pd.Series(np.linspace(100, 120, len(d)), d), pd.Series(25.0, d)
    got = FC.todays(ser, {}, n, v, d[-1])
    assert [s["sym"] for s in got["brk20|vixhi20|long"]] == ["AAA"] and all(k.endswith("|long") for k in got)
    s = got["brk20|vixhi20|long"][0]
    assert s["close"] == 440.0 and s["atr"] > 0 and "20-day" in s["why"]
    assert "brk20|vixhi20|long" not in FC.todays(ser, {}, n, pd.Series(15.0, d), d[-1])  # India VIX under 20
    assert set(FC.todays({}, {"NIFTY": ser["AAA"]}, n, v, d[-1])) == {"idx|none|long", "idx|mktup|long"}


def test_a_failure_in_the_combinations_never_blocks_the_older_lists(monkeypatch, tmp_path):
    from tests.test_b2123_oi_washout import _frames
    f, c = _frames()
    monkeypatch.setattr(G.mh, "load", lambda ds, *a: f if ds == "fno_nse" else c)
    monkeypatch.setattr(G, "combos", lambda *a: 1 / 0)
    out = tmp_path / "x.json"
    assert G.main(["--day", "2026-11-25", "--out", str(out)]) == 0
    p = json.load(open(out))
    assert p["combos"] == {} and "ZeroDivisionError" in p["combos_note"] and p["signals"]


def test_no_list_without_the_days_index_and_vix_close():
    d = pd.bdate_range("2026-12-01", periods=5)
    fno = pd.DataFrame({"typ": "STF", "sym": "A", "date": d})
    idx = pd.concat([pd.DataFrame({"sym": s, "ts": d[:-1], "c": 1.0}) for s in ("^NSEI", "^INDIAVIX")])
    got, why = G.combos(fno, idx)
    assert got == {} and "list day 07-Dec" in why


def test_registered_with_view_and_paper_only():
    import strategy_registry as sr
    by = {s.name: s for s in sr.REGISTRY if s.name in FC.RULES}
    assert set(by) == set(FC.RULES)
    for t, s in by.items():
        assert "PAPER ONLY" in s.notes and f"ACTIVE paper plan in View {FC.RULES[t]['view']}" in s.notes and s.entry_fn is None
        assert s.metrics.pfnet > 1, t


COVERAGE = "futures: Views 8 and 9 paper; buy, short, swing, options, options_multi, commodity, currency: untouched"
