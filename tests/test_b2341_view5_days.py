"""B-2341 (user 1-Jan-2027: View 5 table 5b "does not have date wise profit %... add them and keep populations each day")."""
import datetime as dt
import pathlib

import main

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def ts(d, h=11, mi=0):
    return dt.datetime(2026, 12, d, h, mi, tzinfo=IST).timestamp()


def row(tag, o, c=None, pnl=None):
    return {"tag": tag, "direction": "long", "status": "closed" if c else "open", "pnl_pct": pnl, "opened_ts": o, "close_ts": c}


ROWS = [row("a", ts(22), ts(23), 2.0), row("a", ts(22), ts(23, 15, 25), -0.5), row("a", ts(23), ts(28, 0, 10), 1.25), row("b", ts(29))]


def test_net_percent_is_booked_on_the_ist_day_of_the_close():
    s = {x["tag"]: x for x in main._news_variant_stats(ROWS)}
    assert s["a"]["daily"] == {"2026-12-23": {"n": 2, "wins": 1, "net_pct": 1.5}, "2026-12-28": {"n": 1, "wins": 1, "net_pct": 1.25}}
    assert s["a"]["first_day"] == "2026-12-22" and s["b"]["first_day"] == "2026-12-29" and s["b"]["daily"] == {}
    assert round(sum(d["net_pct"] for d in s["a"]["daily"].values()), 3) == s["a"]["total_net_pct"]


def test_every_trading_day_has_a_column_and_a_new_one_comes_each_day():
    s = main._news_variant_stats(ROWS)
    days = main._news_variant_days(s, dt.date(2026, 12, 30))
    assert days == ["2026-12-30", "2026-12-29", "2026-12-28", "2026-12-24", "2026-12-23", "2026-12-22"]   # 25-Dec holiday, weekend out
    assert main._news_variant_days(s, dt.date(2026, 12, 31)) == ["2026-12-31"] + days
    assert main._news_variant_days([], dt.date(2026, 12, 30)) == ["2026-12-30"]


def test_endpoint_and_page_use_every_row():
    src, page = pathlib.Path("main.py").read_text(), pathlib.Path("static/trade-view5.html").read_text()
    assert "pnl_pct, opened_ts, close_ts FROM news_paper_variants\"" in src and '"news_variant_days": _news_variant_days(' in src
    assert "news_variant_days" in page and "dayCell(v, x)" in page
