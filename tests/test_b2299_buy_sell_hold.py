"""B-2299 (user 2026-12-31): one line, Buy, Sell or Hold, on top of each Nifty commentary block; only the bot's tested NIFTY rules decide."""
import datetime as dt
import json
import os
from contextlib import closing

import pytest

import main
import market_day as M
import nifty_commentary as nc

ROOT = os.path.dirname(os.path.abspath(main.__file__))
D = "2027-01-05"
PREV = {"day": "2027-01-04", "h": 25496.3, "c": 25078.65}
SELL, BUY = M.T_N1, M.T_HHN


def tr(tag, day=D, status="open", net=None, closed=None):
    return {"tag": tag, "day": day, "status": status, "net_pct": net, "at": "12:16", "closed_day": closed}


def test_the_rules_are_the_nifty_rules_of_the_bot_with_their_tested_pfnet():
    assert set(nc.RULES) == {t for t, r in M.INDEX.items() if r["u"] == "NIFTY" and not r.get("paper")}
    res = json.load(open(os.path.join(ROOT, "docs", "backtest_data", "market_day_replay_20261230.json")))["results"]
    for t, (side, _why, pf, score) in nc.RULES.items():
        assert side == ("BUY" if M.INDEX[t]["side"] > 0 else "SELL") and pf > 1
        if t in M.K.INDEX:
            r = json.load(open(os.path.join(ROOT, "docs", "backtest_data", "b2377_books_index_20270102.json")))["results"][t]
            assert round(r["pfnet"], 2) == pytest.approx(pf, abs=.011) and round(r["win_pct"]) == score
        elif t == M.T_HOLN:
            r = next(x for x in json.load(open(os.path.join(ROOT, "docs", "backtest_data", "b2314_events_20261231.json")))["rows"] if x["tag"] == t)
            assert round(r["pfnet"], 2) == pf and round(r["win_pct"]) == score
        elif t != M.T_I15N:
            assert round(res[t]["pfnet_traded"], 2) == pytest.approx(pf, abs=.011)
            assert round(res[t]["win_pct_traded"]) == score
    i15 = json.load(open(os.path.join(ROOT, "docs", "backtest_data", "indicator15_replay_20261231.json")))["results"]["index"]
    assert round(i15["pfnet_traded"], 1) == 2.6 and round(i15["win_pct_traded"]) == nc.RULES[M.T_I15N][3]


def test_a_fired_rule_is_the_call():
    v = nc.verdict(D, [tr(SELL)], PREV, 740)
    assert v["call"] == "SELL" and v["score"] == 54 and "1% under" in v["why"] and "in at 12:16, open" in v["why"]
    v = nc.verdict(D, [tr(BUY, status="closed", net=.4, closed=D)])
    assert v["call"] == "BUY" and "closed +0.40%" in v["why"]
    assert nc.verdict(D, [tr(SELL), tr(BUY)])["call"] == "HOLD" and "disagree" in nc.verdict(D, [tr(SELL), tr(BUY)])["why"]
    assert nc.verdict(D, [tr("someone_else")])["call"] == "HOLD"


def test_hold_says_what_would_change_it():
    v = nc.verdict(D, [], PREV, 690)
    assert v["call"] == "HOLD" and v["score"] == nc.HOLD_SCORE and "at or under 24,828 at 12:15 or 13:15" in v["why"] and "over 25,496 with 70%" in v["why"]
    assert "Sell if" not in nc.verdict(D, [], PREV, 800)["why"] and "Sell if" not in nc.verdict(D, [], PREV)["why"]
    held = nc.verdict(D, [tr(BUY, day="2027-01-04")], PREV, 800)
    assert held["call"] == "HOLD" and held["score"] == 55 and "keep the buy of 04-Jan" in held["why"]
    assert "keep" not in nc.verdict(D, [tr(BUY, day="2027-01-04", status="closed", closed="2027-01-04")])["why"]
    assert "not all live yet" in nc.verdict("2026-12-30", [])["why"]


def rows(closes, vix):
    return [[f"2027-01-0{i + 1}", c + 50, c - 50, c, v] for i, (c, v) in enumerate(zip(closes, vix))]


@pytest.mark.parametrize("closes,vix,call,word", [
    ([100, 101, 102, 103], [12, 13, 14, 15], "SELL", "three days"), ([100, 101, 102, 103], [15, 15, 15, 13], "BUY", "8% or more"),
    ([100, 101, 102, 103], [13, 13, 13, 13], "HOLD", "Sell if Nifty is at or under 102")])
def test_the_next_day(closes, vix, call, word):
    h = rows(closes, vix)
    d = {"day": h[-1][0], "h": h[-1][1], "c": h[-1][3], "hist": h}
    v = nc.next_verdict(d, [])
    assert v["call"] == call and v["score"] == {"SELL": 59, "BUY": 55, "HOLD": 50}[call] and word in v["why"] and "so far" not in v["why"] and "so far" in nc.next_verdict(d, [], True)["why"]


def test_the_day_after_a_holiday_is_a_sell():
    for vix, call, word in (([13, 13, 13, 13], "SELL", "market holiday"), ([15, 15, 15, 13], "HOLD", "disagree")):
        h = rows([100, 101, 102, 103], vix)
        v = nc.next_verdict({"day": h[-1][0], "h": h[-1][1], "c": h[-1][3], "hist": h}, [], holiday=True)
        assert v["call"] == call and word in v["why"]
    assert nc.verdict(D, [tr(M.T_HOLN)])["call"] == "SELL"
    assert [M.after_holiday(main, d) for d in ("2027-01-25", "2027-01-27", "2027-01-28", "2027-03-11")] == [False, True, False, True]


def test_missing_closes_never_give_a_call():
    h = rows([100, 101, 102, 103], [12, 13, 14, 15])
    for d in (None, {"day": "2027-01-09", "c": 1, "hist": h}, {"day": "2027-01-04", "c": 1, "hist": h[-2:]}, {"day": "2027-01-04", "c": 1, "hist": h[:3] + [[*h[3][:4], None]]}):
        assert nc.next_verdict(d, [])["call"] == "HOLD" and "not all there" in nc.next_verdict(d, [])["why"]


def test_trades_are_read_from_view_8(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    ts = dt.datetime(2027, 1, 5, 6, 46, tzinfo=dt.timezone.utc).timestamp()
    with closing(main.get_db()) as c:
        for tag in (SELL, "other"):
            c.execute("INSERT INTO fno_fut_paper_trades (view, tag, day, src_engine, symbol, direction, src_entry_ts, opened_ts, lot_size, fut_entry) "
                      "VALUES (8, ?, ?, 'market_day', 'NIFTY', 'short', ?, ?, 65, 25000)", (tag, D, ts, ts))
        c.commit()
        assert main._nc_trades(c) == [dict(tr(SELL), at="12:16")]


def test_every_block_of_the_page_has_its_call(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    out = main._nc_build(dt.datetime(2026, 12, 23, 8, 0))
    assert len(out["blocks"]) == 3 and all(b["verdict"]["call"] in ("BUY", "SELL", "HOLD") and b["verdict"]["why"].endswith(".") for b in out["blocks"])
    html = open(os.path.join(ROOT, "static", "trade-view6.html")).read()
    assert "b.verdict.call" in html
