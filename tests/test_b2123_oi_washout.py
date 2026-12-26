"""B-2123 (user 2026-12-22): open-interest washout futures in View 8, PAPER ONLY: list, entry, stops, 10-day exit, contract roll,
restore, and no path to a real order."""
import ast
import datetime as dt
import json
import math
import os

import pandas as pd
import pytest
import yaml

import main
import oi_washout as W
from scripts import oi_washout_signals as G

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIG = {"sym": "BEL", "close": 400.0, "atr": 5.0, "oi_chg_pct": -15.0, "move_atr": -0.9, "since_expiry": 3}


def ts(t):
    return (t - dt.timedelta(minutes=330)).replace(tzinfo=dt.timezone.utc).timestamp()


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "oi.db"))
    main.init_db()
    fut = {"token": "F1", "kotak_trading_symbol": "BEL26DECFUT", "lot_size": 100, "expiry": "2026-12-29"}
    e = {"px": {"F1": 400.0}, "spot": 0.0, "fut": fut, "asked": 0,
         "list": {"signal_date": "2026-12-08", "signals": [dict(SIG)], "judged": 218}}
    monkeypatch.setattr(main, "_FNO_FUT_SKIPS", [])
    monkeypatch.setattr(main, "_fno_fut_legs", lambda: {"BEL": {"future": e["fut"], "call": {}, "put": {}}} if e["fut"] else {})
    monkeypatch.setattr(main, "_fno_fut_price", lambda tok, now_ts, fresh_s=600: e["px"].get(str(tok)))
    monkeypatch.setattr(main, "_news_live_ltp", lambda s, now_ts=None: e["spot"])
    monkeypatch.setattr(W, "_ST", {"day": None, "payload": None, "retry_at": 0.0, "error": None, "done": set(), "noted": False})

    def fetch(m):
        e["asked"] += 1
        return e["list"]
    monkeypatch.setattr(W, "_fetch", fetch)
    return e


def step(day, h=9, mi=20, month=12):
    t = dt.datetime(2026 if month == 12 else 2027, month, day, h, mi)
    with main.closing(main.get_db()) as c:
        main._fno_fut_step(c, now=t, now_ts=ts(t), allow_open=False)
        r = [dict(x) for x in c.execute("SELECT * FROM fno_fut_paper_trades ORDER BY id")]
    return r[-1] if r else None


def reasons():
    return [s["reason"] for s in main._FNO_FUT_SKIPS]


# ---------------------------------------------------------------- the list
def _frames(oi_last=85.0, px_last=90.0, miss=False):
    d = pd.bdate_range("2026-10-01", periods=40)
    px = [100.0] * 35 + [98, 96, 94, 92, px_last]
    oi = [100.0] * 35 + [98, 96, 94, 90, oi_last]
    cash = pd.DataFrame({"sym": "AAA.NS", "ts": d, "o": px, "h": [p + 1 for p in px], "l": [p - 1 for p in px], "c": px, "adj": px})
    rows = []
    for exp, part in (("2026-11-24", 0.75), ("2026-12-29", 0.25)):  # a rollover between contracts is not a fall
        rows.append(pd.DataFrame({"sym": "AAA", "date": d, "typ": "STF", "exp": pd.Timestamp(exp), "oi": [x * part for x in oi],
                                  "o": px, "h": [p + 1 for p in px], "l": [p - 1 for p in px], "c": px, "und": px}))
    return pd.concat(rows, ignore_index=True), cash.iloc[:-1] if miss else cash


def test_signal_needs_both_the_oi_fall_and_the_price_fall():
    p = G.build(*_frames())
    assert [s["sym"] for s in p["signals"]] == ["AAA"] and p["judged"] == 1 and p["signal_date"] == "2026-11-25"
    s = p["signals"][0]
    assert s["oi_chg_pct"] == -15.0 and s["close"] == 90.0 and 2 < s["atr"] < 4 and s["since_expiry"] == 1
    assert not G.build(*_frames(oi_last=91.0))["signals"] and not G.build(*_frames(px_last=99.5))["signals"]


def test_a_missing_price_bar_comes_from_the_exchange_file():
    p = G.build(*_frames(miss=True))
    assert p["judged"] == 1 and p["bars_filled"] == 1 and p["signals"][0]["close"] == 90.0


def test_nothing_to_fill():
    f, c = _frames()
    f["und"] = 0.0
    assert G.build(f, c)["bars_filled"] == 0


def test_half_filled_store_is_never_published(monkeypatch, tmp_path):
    f, c = _frames(miss=True)
    f["und"] = 0.0
    monkeypatch.setattr(G.mh, "load", lambda ds, *a: f if ds == "fno_nse" else c)
    out = tmp_path / "x.json"
    assert G.main(["--day", "2026-11-25", "--out", str(out)]) == 1 and not out.exists()


def _brk_frames(oi_last=94.0, px=(99.5, 98.0), n=70):
    """Flat for months, then the closes `px`; lows sit 1 under the close, so 99 is the 55-day low before the fall."""
    d = pd.bdate_range("2026-08-03", periods=n)
    c = [100.0] * (n - len(px)) + list(px)
    oi = [100.0] * (n - 1) + [oi_last]
    base = {"o": c, "h": [p + 1 for p in c], "l": [p - 1 for p in c], "c": c}
    cash = pd.DataFrame(dict(base, sym="AAA.NS", ts=d, adj=c))
    return pd.DataFrame(dict(base, sym="AAA", date=d, typ="STF", exp=pd.Timestamp("2026-12-29"), oi=oi, und=c)), cash


def test_breakdown_list_b2165():
    p = G.build(*_brk_frames(px=(100.0, 98.0)))
    assert [s["sym"] for s in p["breakdowns"]] == ["AAA"] and p["judged_brk"] == 1 and p["signals"] == []
    assert p["breakdowns"][0]["low55"] == 99.0 and p["breakdowns"][0]["oi_chg_pct"] == -6.0
    assert not G.build(*_brk_frames(oi_last=96.0, px=(100.0, 98.0)))["breakdowns"]  # OI fell under 5%
    assert not G.build(*_brk_frames(px=(100.0, 99.2)))["breakdowns"]  # not under the low
    assert not G.build(*_brk_frames(px=(98.0, 96.0)))["breakdowns"]  # second close under it, not the first
    p = G.build(*_brk_frames(px=(100.0, 98.0), n=50))
    assert p["judged"] == 1 and p["judged_brk"] == 0 and not p["breakdowns"]  # too little history: not judged


# ---------------------------------------------------------------- entry
def test_opens_one_lot_near_the_open_once(env):
    r = step(9)
    assert (r["view"], r["tag"], r["direction"], r["lot_size"], r["fut_entry"]) == (8, W.TAG, "long", 100, 400.0)
    assert json.loads(r["state"])["risk"] == 20.0 and "stop 380.00" in r["open_reason"]
    assert step(9, 9, 21)["id"] == r["id"] and env["asked"] == 1


def test_an_older_list_is_never_used_and_is_reported(env):
    env["list"]["signal_date"] = "2026-12-07"
    assert step(9) is None and step(9, 9, 22) is None and env["asked"] == 1
    assert step(9, 9, 26) is None and env["asked"] == 2
    assert step(9, 10, 32) is None and reasons() == ["skipped_no_signal_list"]
    env["list"]["signal_date"] = "2026-12-08"
    assert step(9, 11, 0) is None


@pytest.mark.parametrize("change,why", [
    ({"fut": None}, "skipped_future_not_in_feed"), ({"px": {}}, "skipped_future_no_price"),
    ({"px": {"F1": 200.0}}, "skipped_price_jump"),
    ({"fut": {"token": "F1", "lot_size": 100, "expiry": "2026-12-10"}}, "skipped_near_expiry")])
def test_skips_are_logged(env, change, why):
    env.update(change)
    assert step(9) is None and step(9, 10, 31) is None and reasons() == [why]


def test_no_second_trade_while_one_is_open(env):
    a = step(9)
    env["list"] = {"signal_date": "2026-12-09", "signals": [dict(SIG)]}
    assert step(10)["id"] == a["id"]


# ---------------------------------------------------------------- exits
def test_four_atr_stop(env):
    step(9)
    env["px"]["F1"] = 380.5
    assert step(9, 11)["status"] == "open"
    env["px"]["F1"] = 379.0
    r = step(9, 12)
    assert r["status"] == "closed" and r["close_reason"] == "stop_4atr" and r["gross_inr"] == -2100.0


def test_breakeven_starts_the_day_after_a_close_half_r_up(env):
    step(9)
    env["px"]["F1"] = 411.0
    step(9, 14)  # not a close yet
    assert "be_day" not in json.loads(step(9, 15, 19)["state"])
    assert json.loads(step(9, 15, 21)["state"])["be_day"] == "2026-12-09"
    env["px"]["F1"] = 399.0
    assert step(9, 15, 25)["status"] == "open"
    assert step(10)["close_reason"] == "breakeven_stop"


def test_out_at_the_close_of_the_tenth_trading_day(env):
    step(9)
    last = next(d for d in range(9, 32) if W.held_days(main, "2026-12-09", dt.date(2026, 12, d)) == W.HOLD_DAYS)
    assert step(last, 15, 19)["status"] == "open" and step(last, 15, 21)["close_reason"] == "time_10d"


def test_a_split_rescales_the_trade_and_a_real_crash_hits_the_stop(env):
    step(9)
    env["px"]["F1"], env["fut"] = 200.0, dict(env["fut"], lot_size=200)
    r = step(10)
    assert r["status"] == "open" and (r["lot_size"], r["fut_entry"]) == (200, 200.0) and json.loads(r["state"])["risk"] == 10.0
    env["px"]["F1"] = 120.0
    assert step(11)["close_reason"] == "stop_4atr"


def test_breakdown_variant_has_its_own_stop_and_three_day_exit(env):
    env["list"].update(signals=[], breakdowns=[dict(SIG, oi_chg_pct=-6.0, low55=401.0)])
    r = step(9)
    assert r["tag"] == W.TAG_BRK and json.loads(r["state"])["risk"] == 7.5 and "55-day low 401.0" in r["open_reason"]
    assert step(10, 15, 21)["status"] == "open" and step(11, 15, 19)["status"] == "open"
    assert step(11, 15, 21)["close_reason"] == "time_3d"
    env["list"].update(signal_date="2026-12-11")
    assert step(14)["status"] == "open"
    env["px"]["F1"] = 392.0
    assert step(14, 12)["close_reason"] == "stop_1.5atr"


def test_both_variants_can_hold_the_same_stock(env):
    env["list"]["breakdowns"] = [dict(SIG, low55=401.0)]
    step(9)
    step(9, 9, 21)
    env["px"]["F1"] = 392.0  # under the 1.5 ATR stop, far above the 4 ATR stop
    step(9, 12)
    with main.closing(main.get_db()) as c:
        got = {r["tag"]: r["status"] for r in c.execute("SELECT tag, status FROM fno_fut_paper_trades")}
    assert got == {W.TAG: "open", W.TAG_BRK: "closed"}


def test_a_list_made_before_b2165_still_works(env):
    assert "breakdowns" not in env["list"] and step(9)["tag"] == W.TAG and W.status()["breakdowns"] == 0
    assert W.status()["rolls"] == 0  # and before B-2151


# ---------------------------------------------------------------- B-2151 roll return
def _curve(gaps, day="2026-12-01", near="2026-12-29", nxt="2027-01-25"):
    """Stock futures on the last day of November and on `day`: next contract dearer by gaps[sym] percent."""
    out = []
    for d in ("2026-11-30", day):
        for s, g in gaps.items():
            for e, px in ((near, 100.0), (nxt, 100.0 * (1 + g / 100))):
                out.append((s, pd.Timestamp(d), pd.Timestamp(e), px))
    return pd.DataFrame(out, columns=["sym", "date", "exp", "settle"])


def test_roll_return_ranks_the_near_contract_against_the_next():
    f = _curve({"A": 0.5, "B": -1.0, "C": 0.0, "BAD": -20.0})
    r = W.roll_returns(f, "2026-12-01")
    assert list(r) == ["B", "C", "A"]  # BAD is over 100% a year: a wrong print
    assert r["B"] == pytest.approx(math.log(1 / 0.99) * 365 / 27) and r["C"] == 0
    assert W.roll_returns(f, "2026-11-30") == {}  # no earlier session in the data: not judged
    later = pd.concat([f, _curve({"A": 0.5, "B": -1.0}, day="2026-12-02")]).drop_duplicates()
    assert W.roll_returns(later, "2026-12-02") == {}  # not the first session of the month
    soon = _curve({"A": 0.5}, near="2026-12-04")
    assert W.roll_returns(soon, "2026-12-01") == {}  # 3 days left: only one contract counts


def test_the_list_carries_the_ten_highest(monkeypatch):
    fno, cash = _frames()
    monkeypatch.setattr(W, "roll_returns", lambda f, day: {**{f"S{i}": 0.5 - i / 100 for i in range(9)}, "AAA": 0.1, "ZZZ": 0.0})
    p = G.build(fno, cash)
    assert [(s["sym"], s["rank"], s["roll_pct"]) for s in p["rolls"]] == [("AAA", 10, 10.0)] and p["rolls"][0]["atr"] > 0  # the others have no share price here


def test_roll_return_trade_runs_twenty_days_without_a_breakeven_step(env):
    env["fut"]["expiry"] = "2027-01-25"
    env["list"].update(signals=[], rolls=[dict(SIG, roll_pct=6.5, rank=2)])
    r = step(9)
    assert r["tag"] == W.TAG_ROLL and json.loads(r["state"])["risk"] == 20.0 and "roll return 6.5% a year, rank 2" in r["open_reason"]
    env["px"]["F1"] = 440.0  # two R up at the close: the stop still stays 4 ATR under the entry
    assert step(9, 15, 21)["status"] == "open"
    env["px"]["F1"] = 390.0
    assert step(10)["status"] == "open" and "be_day" not in json.loads(step(10, 15, 21)["state"])
    env["px"]["F1"] = 380.0
    assert step(11)["close_reason"] == "stop_4atr"


def test_roll_return_trade_ends_on_the_twentieth_day(env):
    env["fut"]["expiry"] = "2027-02-23"
    env["list"].update(signals=[], rolls=[dict(SIG, roll_pct=6.5, rank=2)])
    step(9)
    d, n = dt.date(2026, 12, 9), 1
    while n < 20:
        d += dt.timedelta(days=1)
        n += bool(main._nse_regular_trading_day(d))
    assert step(d.day, 15, 19, month=d.month)["status"] == "open"
    assert step(d.day, 15, 21, month=d.month)["close_reason"] == "time_20d"


# ---------------------------------------------------------------- contract roll
def _to_expiry(env):
    env["list"]["signal_date"] = "2026-12-23"
    assert step(24)["status"] == "open"
    env["px"]["F1"] = 404.0
    assert step(29, 15, 29)["status"] == "open"  # expiry day: held, not closed
    env["px"] = {"F2": 412.0}
    env["fut"] = {"token": "F2", "kotak_trading_symbol": "BEL27JANFUT", "lot_size": 100, "expiry": "2027-01-25"}


def test_roll_keeps_the_profit_and_does_not_count_the_premium(env):
    _to_expiry(env)
    env["spot"] = 408.0  # share up 4 overnight; the January future carries a 4 premium
    r = step(30)
    at = 404.0 * 412.0 / 408.0
    assert r["fut_symbol"] == "BEL27JANFUT" and r["fut_token"] == "F2" and abs(r["fut_entry"] - (400 + at - 404)) < 1e-3
    assert abs((412.0 - r["fut_entry"]) - 8.0) < 0.1  # 4 before the roll + 4 overnight
    cost = json.loads(r["state"])["roll_cost"]
    env["px"]["F2"] = 380.0
    r = step(31)
    assert r["status"] == "closed" and cost > 40 and r["net_inr"] == round(r["gross_inr"] - r["cost_inr"], 2)
    plain = main._ffh.trade_result("long", 100, r["fut_entry"], 380.0)
    assert r["cost_inr"] == round(plain["cost_inr"] + cost, 2)


def test_roll_without_a_share_price_waits_then_leaves_the_gap_out(env):
    _to_expiry(env)
    assert step(30, 9, 20)["fut_symbol"] == "BEL26DECFUT"
    r = step(30, 9, 31)
    assert r["fut_symbol"] == "BEL27JANFUT" and r["fut_entry"] == 408.0 and "not counted" in r["open_reason"]


def test_roll_that_finds_no_contract_closes_at_the_last_mark(env):
    _to_expiry(env)
    env["fut"] = None
    assert step(30, 10, 0)["status"] == "open"
    r = step(30, 11, 1)
    assert r["close_reason"] == "roll_failed_last_mark" and r["fut_exit"] == 404.0


# ---------------------------------------------------------------- storage, page, registry, safety
def test_the_trade_survives_a_wipe_with_its_stop(env, tmp_path, monkeypatch):
    step(9)
    rows = main.fno_fut_paper_export()["rows"]
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "new.db"))
    main.init_db()
    with main.closing(main.get_db()) as c:
        assert main._fno_fut_merge_into_db(c, json.loads(json.dumps(rows))) == 1
    env["px"]["F1"] = 379.0
    assert step(9, 12)["close_reason"] == "stop_4atr"


def test_no_open_before_the_archive_is_restored(env, monkeypatch):
    monkeypatch.setattr(main, "_fno_fut_git_ready", lambda: False)
    assert step(9) is None


def test_view_8_shows_it(env):
    step(9)
    d = main.fno_fut_paper(view=8)
    assert {W.TAG, W.TAG_BRK, W.TAG_ROLL} <= {v["tag"] for v in d["variants"]} and d["oi_washout"]["signals"] == 1 and "oi_washout_fut" in d["rule"]
    assert W.TAG not in [v["tag"] for v in main.fno_fut_paper(view=9)["variants"]]


@pytest.mark.parametrize("tag", [W.TAG, W.TAG_BRK, W.TAG_ROLL])
def test_registered_as_paper_only(tag):
    import strategy_registry as sr
    s = next(x for x in sr.REGISTRY if x.name == tag)
    assert "ACTIVE paper plan in View 8" in s.notes
    assert s.entry_fn is None and s.metrics.pfnet > 1 and "PAPER ONLY" in s.notes and s.categories == (sr.TradeCategory.FUTURES,)


def test_no_order_code():
    src = open(os.path.join(ROOT, "oi_washout.py")).read()
    names = {n.attr for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Attribute)}
    assert not {n for n in names if "order" in n.lower() or "kotak" in n.lower() or n.startswith("_real")}


def test_workflow_publishes_without_a_commit():
    j = yaml.safe_load(open(os.path.join(ROOT, ".github", "workflows", "market-history.yml")))["jobs"]["oi_washout"]
    assert j["needs"] == "collect" and "always()" in j["if"]
    run = " ".join(s.get("run", "") for s in j["steps"])
    assert "oi_washout_signals.py --publish" in run and "git " not in run
    need = j["steps"][0]["with"]["sparse-checkout"]
    assert all(f in need for f in ("/market_history.py", "/oi_washout.py", "/scripts/market_history_collect.py"))
