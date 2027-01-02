"""B-2386 / B-2387 (user 2027-01-02, "Anything with pfnet >1 has to be wired for real money trade"): book_rules2.py on stock futures and shares."""
import ast
import json
import os

import numpy as np
import pandas as pd
import pytest
import yaml

import book_rules2 as R
import book_shares as K
import main
import oi_washout as W
from tests.test_b2123_oi_washout import ROOT, env, reasons, step  # noqa: F401
from tests.test_b2375_books import FALL, RISE, bars

DATA = os.path.join(ROOT, "docs", "backtest_data")
STEEP = list(np.geomspace(10, 100, 280))
DAY = "2026-12-08"                                    # a Tuesday


def found(df, keys=None, day=DAY, h1=None):
    keys = keys or [x[0] for x in (*R.FUT.values(), *R.SHARE.values()) if x[0][0] in "nd"]
    got = R.lists({s: {"sym": s, "close": 100.0, "atr": 2.0} for s in df["sym"].unique()}, df, day, keys, h1)
    return {k for k, v in got.items() if v}


def test_daily_rules_fire_on_their_candle_and_in_their_trend():
    f = (100, 100, 91, 92, 1e6)
    assert "n_fall7_l_up" in found(bars(STEEP, [f])) and "n_fall7_l_up" not in found(bars(FALL, [f]))
    assert "n_fall7_l_up" not in found(bars(STEEP, [(100, 100, 93, 94, 1e6)]))
    up = (103, 105, 102.5, 104.5, 1e6)
    assert "n_gapup1.5_l_all" in found(bars(RISE, [up])) and "n_gapup1.5_l_all" not in found(bars(RISE, [(103, 103.5, 101, 102, 1e6)]))
    g = (103, 105, 102.5, 104.5, 2e6)
    assert "d_breakaway_l_all" in found(bars(RISE, [g])) and "d_breakaway_l_all" not in found(bars(RISE, [up]))


def test_average_cross_both_ways():
    path = list(np.linspace(100, 140, 260)) + list(np.linspace(140, 105, 60))
    f = R.frames(bars(path), DAY, 1500)
    for side, hits in ((1, 0), (-1, 1)):
        m = R.rules(*R._logs(f, side), {"cross20_50"})["cross20_50"].iloc[60:]
        assert int(m.sum().iloc[0]) == hits
    day = m.index[m.iloc[:, 0]][0]
    c = np.log(f["c"])
    gap = (c.rolling(20).mean() - c.rolling(50).mean()).iloc[:, 0]
    assert gap[day] < 0 <= gap.shift()[day]


def test_weekly_rule_is_listed_daily_but_ends_with_its_week():
    assert R.week_end("2026-12-11", "2026-12-14") and R.week_end("2026-12-24", "2026-12-28")      # Friday; Thursday before the Christmas holiday
    assert not R.week_end("2026-12-08", "2026-12-09") and R.week_end("2026-12-31", "2027-01-04") and not R.week_end("2026-12-31", "2027-01-01")
    d = bars(list(np.geomspace(10, 100, 320)) + [100, 99, 97, 92], end="2026-12-11")
    assert "w_panic5_l_up" in found(d, ["w_panic5_l_up"], "2026-12-11")
    w = R.weeks(R.frames(d, "2026-12-11", 1500))
    assert w["c"].index[-1] == pd.Timestamp("2026-12-11") and w["o"].iloc[-1, 0] == 100 and w["l"].iloc[-1, 0] == pytest.approx(92 * .995) and w["c"].iloc[-1, 0] == 92


def hours(daily, tz):
    """Seven 1h candles for each daily one of the last 60 sessions, straight from open to close."""
    out = []
    for r in daily.tail(60).itertuples():
        p = np.linspace(r.o, r.c, 8)
        for i in range(7):
            out.append((r.sym, r.ts + pd.Timedelta(minutes=555 + 60 * i), p[i], max(p[i], p[i + 1]), min(p[i], p[i + 1]), p[i + 1], 1000))
    d = pd.DataFrame(out, columns=["sym", "ts", "o", "h", "l", "c", "v"])
    d["ts"] = d["ts"].dt.tz_localize("Asia/Kolkata")
    return d if tz else d.assign(ts=R.epoch(d["ts"]))


def test_four_hour_rule_takes_the_stores_times_and_refuses_an_old_file():
    g = [(97, 97.5, 96.5, 97, 1e6), (94, 94.5, 93.5, 94, 1e6), (91, 91.5, 90.5, 91, 1e6)]
    d, k = bars(STEEP, g), ["h_gaps3_l_up"]
    for tz in (True, False):                          # market_history.load gives a zone, the raw file seconds
        h = hours(d, tz)
        assert R.epoch(h["ts"]).iloc[0] % 86400 == 13500              # 09:15 IST = 03:45 UTC
        assert found(d, k, h1=h) == set(k)
        last = R.epoch(h["ts"]).max() - 86400
        assert found(d, k, h1=h[R.epoch(h["ts"]) <= last]) == set()   # no candle of the day itself: no list
    assert found(d, k) == set() and len(R.four_hour(hours(d, True))["c"]) == 120


def test_a_new_listing_and_a_missing_day_are_left_out():
    f = (100, 100, 91, 92, 1e6)
    both = pd.concat([bars(STEEP, [f]), bars(STEEP[-100:], [f], "NEW"), bars(STEEP, [f], "LATE", "2026-12-07")])
    got = R.lists({s: {"sym": s} for s in ("BEL", "NEW", "LATE")}, both, DAY, ["n_fall7_l_up"])
    assert [r["sym"] for r in got["n_fall7_l_up"]] == ["BEL"] and "fell 7%" in got["n_fall7_l_up"][0]["why"]


def test_wired_with_the_numbers_of_the_replay():
    rows = {r["tag"]: r for r in json.load(open(os.path.join(DATA, "b2386_books_20270102.json")))["rows"]}
    assert set(rows) == set(R.FUT) and set(R.FUT) <= set(W.BOOK_TAGS) and not set(R.FUT) & set(W.book_rules.FUT)
    for t, (key, k, hold, tg, sd) in R.FUT.items():
        r, x = rows[t], W.RULES[t]
        assert (r["k"], r["hold"], r["dir"]) == (k, hold, "long" if sd > 0 else "short") and r["pfnet"] > 1.2 and r["pfnet"] > r["same_day_others_pf"]
        assert min(r["without_5_best_days"], r["one_trade_a_day"]) > 1
        assert (x["key"], x["atr_k"], x["hold"], x["target_r"], x["side"], x["week_end"]) == (key, k, hold, tg, sd, key[0] == "w")
        assert ("__1w__" in t) == (key[0] == "w") and ("__4h__" in t) == (key[0] in "hp") and ("__short__" in t) == (sd < 0)
        assert main._registry_entry(t).metrics.pfnet == pytest.approx(r["pfnet"]) and "real money" in main._registry_entry(t).notes
    assert set(R.FUT) <= set(main._fno_view_backtest_stats(8))
    sh = json.load(open(os.path.join(DATA, "b2387_books_shares_20270102.json")))["shares"]
    assert set(sh) == set(R.SHARE) and set(sh) <= set(K.SWING)
    for t, r in sh.items():
        assert main._registry_entry(t).metrics.pfnet == pytest.approx(r["pf80"]) and r["pf80"] > max(1, r["others80"]) and K.SWING[t] in K.SAY


def test_weekly_future_opens_only_after_the_week_has_ended(env):  # noqa: F811
    tag = next(t for t, x in R.FUT.items() if x[0] == "w_panic5_l_up")
    row = {"sym": "BEL", "close": 400.0, "atr": 5.0, "why": R.SAY["w_panic5_l_up"], "since_expiry": 3}
    env["list"] = {"signal_date": "2026-12-08", "signals": [], "w_panic5_l_up": [row]}
    assert step(9) is None and "skipped_not_the_entry_day" not in reasons()
    env["list"] = {"signal_date": "2026-12-11", "signals": [], "w_panic5_l_up": [row]}
    r = step(14)
    assert r["tag"] == tag and r["direction"] == "long" and json.loads(r["state"])["risk"] == 7.5
    env["px"]["F1"] = 408.0                           # 1R target = 407.50
    step(14, 11, 0)
    with main.closing(main.get_db()) as c:
        x = c.execute("SELECT status, close_reason FROM fno_fut_paper_trades").fetchone()
    assert (x["status"], x["close_reason"]) == ("closed", "target_1r")


def test_short_future_stops_above_the_entry(env):  # noqa: F811
    env["list"] = {"signal_date": "2026-12-08", "signals": [], "n_cross5_125_s_up": [{"sym": "BEL", "close": 400.0, "atr": 5.0, "why": "x", "since_expiry": 3}]}
    assert step(9)["direction"] == "short"
    env["px"]["F1"] = 405.5
    step(9, 11, 0)
    with main.closing(main.get_db()) as c:
        assert c.execute("SELECT close_reason FROM fno_fut_paper_trades").fetchone()[0] == "stop_1atr"


def test_shares_carry_their_own_stop_and_session_count(monkeypatch):
    t4 = "book46_share__rsi9under30_uptrend__long__1d__atr4d0_h4__v1"
    t1 = "book47_share__threewavefall_downtrend__long__1d__atr1d0_h12__v1"
    old = next(iter(K.R.SHARE))
    assert K.PLAN[t4] == (4.0, 4) and K.stop_price(100, 2, t1) == 98 and K.stop_price(100, 2, t4) == 92 and K.stop_price(100, 2, old) == K.stop_price(100, 2) == 92
    assert set(K.PLAN) == set(K.SWING) and all("sessions" in main._registry_entry(t).notes and f"{K.PLAN[t][0]:g} x ATR" in main._registry_entry(t).notes for t in R.SHARE)
    seen = {}
    week = next(t for t, x in R.SHARE.items() if x[0][0] == "w")
    monkeypatch.setattr(main, "_nse_equity_market_open_now", lambda: True)
    monkeypatch.setattr(K, "todays", lambda f, p, d: {t1: [("A.NS", 2.0, "")], t4: [("B.NS", 2.0, "")], week: [("C.NS", 2.0, "")]})
    monkeypatch.setattr(main, "_list_swing_enter", lambda c, tag, rows, stop, why, day, cap, today: seen.update({tag: stop(100, 2.0)}) or 1)
    monkeypatch.setattr(main, "_prev_regular_session", lambda d: "2026-12-08")
    assert main._run_book_swing_entries(None, {}, 1e5, "2026-12-09") == 2 and seen == {t1: 98.0, t4: 92.0}
    monkeypatch.setattr(main, "_prev_regular_session", lambda d: "2026-12-11")
    assert main._run_book_swing_entries(None, {}, 1e5, "2026-12-14") == 3 and week in seen


def test_share_lists_from_the_bots_own_candles():
    d = bars(STEEP, [(100, 100, 91, 92, 1e6)], end="2026-12-08")
    f = pd.DataFrame({"Date": d.ts.dt.strftime("%Y-%m-%d"), "Open": d.o, "High": d.h, "Low": d.l, "Close": d.c, "Volume": d.v})
    li = K.lists({"AAA.NS": f}, DAY)
    assert [r[0] for r in li["book66_share__fall7pct_uptrend__long__1d__atr2d5_h12__v1"]] == ["AAA.NS"] and set(li) == set(K.SWING)


def test_the_nightly_job_checks_out_every_module_it_imports():
    """B-2388: book_rules.py was missing from the job's file list, so after the deploy no View 8 list would have been made."""
    def local(path):
        names = set()
        for n in ast.parse(open(os.path.join(ROOT, path)).read()).body:          # what it needs to start
            names |= {a.name for a in n.names} if isinstance(n, ast.Import) else {n.module or ""} if isinstance(n, ast.ImportFrom) else set()
        return {x.replace(".", "/") + ".py" for x in names if os.path.exists(os.path.join(ROOT, x.replace(".", "/") + ".py"))}
    todo, need = ["scripts/oi_washout_signals.py"], set()
    while todo:
        p = todo.pop()
        if p not in need and p != "main.py":
            need.add(p)
            todo += local(p)
    jobs = yaml.safe_load(open(os.path.join(ROOT, ".github", "workflows", "market-history.yml")))["jobs"]
    step_ = next(j for j in jobs.values() if any("oi_washout_signals.py" in str(s.get("run", "")) for s in j["steps"]))["steps"][0]
    have = {x.strip().lstrip("/") for x in step_["with"]["sparse-checkout"].split()}
    assert need <= have, sorted(need - have)
