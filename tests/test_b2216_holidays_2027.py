"""B-2216: the official 2027 closes are in the code, and the morning-only MCX day of 1-Jan-2027 ends at 17:00 IST."""
import ast
import datetime as dt
import glob
import os

import pytest

import main

_entry_closed, _must_exit = main._single_leg_entry_closed, main._single_leg_must_exit_today  # conftest stubs both per test
DAYS = ["2027-01-26", "2027-03-10", "2027-03-22", "2027-03-26", "2027-04-14", "2027-04-15", "2027-04-19", "2027-05-17",
        "2027-06-16", "2027-10-29"]


@pytest.fixture(autouse=True)
def _no_feed(monkeypatch):
    monkeypatch.setitem(main._exchange_cal_feed, "nse", frozenset())
    monkeypatch.setitem(main._exchange_cal_feed, "years", frozenset())


def test_nse_days_without_the_feed():
    d, shut = dt.date(2027, 1, 1), []
    while d.year == 2027:
        if d.weekday() < 5 and not main.is_nse_trading_day(d):
            shut.append(d.isoformat())
        d += dt.timedelta(days=1)
    assert shut == DAYS


def test_nse_still_needs_both_sources_when_the_feed_has_2027(monkeypatch):
    monkeypatch.setitem(main._exchange_cal_feed, "years", frozenset({"2027"}))
    monkeypatch.setitem(main._exchange_cal_feed, "nse", frozenset({"2027-01-26"}))
    assert main.nse_holiday("2027-01-26")
    assert not main.nse_holiday("2027-03-10")  # sources disagree = open, protection runs


@pytest.mark.parametrize("hhmm,entry_shut,must_exit,live", [
    ((16, 29), False, False, True), ((16, 30), True, False, True), ((16, 40), True, True, True), ((17, 0), True, True, False)])
def test_mcx_option_is_sold_before_the_morning_close_of_1_jan(hhmm, entry_shut, must_exit, live):
    now = dt.datetime(2027, 1, 1, *hhmm)
    row = {"day": "2027-01-01", "exchange_segment": "mcx_fo", "strategy_tag": "single_leg_x"}
    assert _entry_closed("mcx_fo", now) is entry_shut
    assert _must_exit(row, now) is must_exit
    assert main._mcx_session_live(now) is live
    assert main.category_market_open("commodity", now) is live


def test_alarm_window_and_segment_on_1_jan():
    assert "mcx_fo" in main._b2045_segments(dt.datetime(2027, 1, 1, 16, 56))
    assert main._fo_segment_open("mcx_fo", dt.datetime(2027, 1, 1, 16, 54))
    assert not main._fo_segment_open("mcx_fo", dt.datetime(2027, 1, 1, 16, 55))


@pytest.mark.parametrize("day,close", [("2026-12-31", 23 * 60 + 30), ("2027-01-04", 23 * 60 + 30), ("2027-07-15", 23 * 60 + 55)])
def test_other_days_unchanged(day, close):
    d = dt.datetime.fromisoformat(day)
    assert main.mcx_close_min(d) == main.mcx_close_min(d.date()) == close
    assert main._fo_segment_open("mcx_fo", d.replace(hour=23, minute=24))
    assert not main._fo_segment_open("mcx_fo", d.replace(hour=23, minute=25))


def test_trader_skills_carry_the_same_days():
    root, seen = os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 0
    for f in glob.glob(os.path.join(root, ".claude", "skills", "trader-*", "*.py")):
        for node in ast.walk(ast.parse(open(f).read())):
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "NYSE_HOLIDAYS":
                assert set(ast.literal_eval(node.value)) == set(main.NSE_HOLIDAYS), f
                seen += 1
    assert seen == 5
