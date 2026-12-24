"""B-2187: a stock with confirmed news on 2 trading days in a row is not tracked for the next 28 days; open trades and the
bad-news exit of a real holding go on. NSE is shut on 25-Dec-2026 (Friday)."""
import datetime as dt
import json
from contextlib import closing
from unittest.mock import MagicMock

import pytest

import main
from tests.test_news_trades_b1541 import BAD2, CALM, GOOD2, GOOD3, _agg

S = "XYZ.NS"


def ts(day, hhmm="11:00"):
    return (dt.datetime.strptime(f"{day} {hhmm}", "%Y-%m-%d %H:%M") - dt.datetime(1970, 1, 1)).total_seconds() - 19800


@pytest.fixture(autouse=True)
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "n.db"))
    main.init_db()
    for x in (main._news_finding_noted, main._news_pause_skips, main._NEWS_ACTIONABLE):
        x.clear()
    monkeypatch.setattr(main, "_news_pause_seeded", [False])
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "")
    monkeypatch.setattr(main, "_news_market_reacting", lambda *a, **k: (False, "no"))
    monkeypatch.setattr(main, "_news_real_open", MagicMock(return_value=False))
    monkeypatch.setattr(main, "_news_real_close", MagicMock(return_value=False))


def q(sql, *a):
    with closing(main.get_db()) as c:
        rows = [dict(r) for r in c.execute(sql, a).fetchall()]
        return rows


def step(day, news=GOOD2, px=100.0, sym=S, hhmm="11:00"):
    t = ts(day, hhmm)
    with closing(main.get_db()) as c:
        st = _agg(news)
        main._news_note_actionable(sym, st, t, c)
        a = main._news_trades_step(c, sym, st, t, px)
        return a + main._news_variants_step(c, sym, st, t, px)


def test_two_trading_days_in_a_row_pause_for_28_calendar_days():
    w = main._news_pause_windows
    assert w(["2026-12-22"]) == []                                                  # one day
    assert w(["2026-12-22", "2026-12-23"]) == [("2026-12-24", "2027-01-20")]        # 28 days, both ends counted
    assert w(["2026-12-21", "2026-12-23"]) == []                                    # a gap resets
    assert w(["2026-12-21", "2026-12-23", "2026-12-24"]) == [("2026-12-25", "2027-01-21")]
    assert w(["2026-12-18", "2026-12-21"]) == [("2026-12-22", "2027-01-18")]        # Friday, Monday
    assert w(["2026-12-24", "2026-12-28"]) == [("2026-12-29", "2027-01-25")]        # holiday Friday + weekend
    # days found during a pause count for nothing; counting starts again after it
    assert w(["2026-12-22", "2026-12-23", "2026-12-24", "2027-01-20", "2027-01-21"]) == [("2026-12-24", "2027-01-20")]
    assert len(w(["2026-12-22", "2026-12-23", "2027-01-21", "2027-01-22"])) == 2


def test_second_day_trades_pause_starts_the_day_after_and_day_29_trades_again():
    assert (S, "long", "open") in step("2026-12-22")
    step("2026-12-22", CALM, hhmm="12:00")  # closes: sentiment weak
    assert (S, "short", "open") in step("2026-12-23", BAD2)  # the other direction counts for the same stock
    step("2026-12-23", CALM, hhmm="12:00")
    assert step("2026-12-24") == [] and step("2027-01-20") == []
    assert (S, "long", "open") in step("2027-01-21")
    assert main._news_real_open.call_count == 3
    assert main._news_pause_skips == {("2026-12-24", S), ("2027-01-20", S)}  # each dropped trigger was logged
    assert q("SELECT DISTINCT status FROM real_trades WHERE symbol = ?", S) == [{"status": "skipped_news_paused"}]


def test_a_dropped_trigger_is_logged_once_a_day_across_a_restart():
    step("2026-12-22"), step("2026-12-22", CALM, hhmm="12:00"), step("2026-12-23", CALM), step("2026-12-23")
    step("2026-12-23", CALM, hhmm="12:00")
    step("2026-12-24"), step("2026-12-24", hhmm="12:00")
    main._news_pause_skips.clear()  # a restart forgets the memory, the log row stays
    step("2026-12-24", hhmm="13:00")
    assert len(q("SELECT 1 FROM real_trades WHERE status = 'skipped_news_paused'")) == 1


def test_open_trade_of_a_paused_stock_gets_no_added_unit_but_still_exits():
    step("2026-12-22", px=100.0)
    step("2026-12-23", px=100.2)
    acts = step("2026-12-24", GOOD3, 104.0)  # 3 publishers would add a unit: not in a pause
    assert {a[2] for a in acts} <= {"close"} and all(a[1] != "long" for a in acts)  # only 2-day variants reach their max hold
    r = q("SELECT units, stop_price, status FROM news_trades")[0]
    assert r["units"] == 1 and r["stop_price"] == 103.5 and r["status"] == "open"  # the trail still moves
    acts = step("2026-12-24", GOOD3, 103.0, hhmm="12:00")
    assert (S, "long", "close") in acts and q("SELECT close_reason FROM news_trades")[0]["close_reason"].startswith("stop hit")
    assert not q("SELECT 1 FROM news_paper_variants WHERE status = 'open' AND stop_price >= 103.01")


def test_sweep_skips_a_paused_stock_unless_really_held(monkeypatch):
    read = []
    monkeypatch.setattr(main.news_signals, "stock_items", lambda s: read.append(s) or [])
    monkeypatch.setattr(main, "_news_live_ltp", lambda *a: 0.0)
    for d in ("2026-12-22", "2026-12-23"):
        main._news_mark_finding(S, d), main._news_mark_finding("HELD.NS", d)
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO real_positions_swing (symbol, kotak_trading_symbol, qty, entry_price, opened_at, day, stop_loss) "
                  "VALUES ('HELD.NS', 'HELD-EQ', 1, 100, 1, '2026-12-23', 90)")
        c.commit()
    main._news_sweep_cursor[0] = 0
    main._news_sweep_watchlist(ts("2026-12-24"), [S, "HELD.NS", "OTHER.NS"])
    assert read == ["HELD.NS", "OTHER.NS"]
    main._news_sweep_cursor[0] = 0
    main._news_sweep_watchlist(ts("2027-01-21"), [S])
    assert read[-1] == S


@pytest.mark.parametrize("switch, exits", [(False, True), (True, False)])
def test_bad_news_exit_of_a_real_holding(monkeypatch, switch, exits):
    now = ts("2026-12-24")
    monkeypatch.setattr(main, "NEWS_PAUSE_HOLDING_EXITS", switch)
    monkeypatch.setattr(main.time, "time", lambda: now)
    monkeypatch.setattr(main, "_news_live_ltp", lambda *a: 100.0)
    sold = MagicMock()
    monkeypatch.setattr(main, "_maybe_place_real_swing_exit", sold)
    for d in ("2026-12-22", "2026-12-23"):
        main._news_mark_finding(S, d)
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO real_positions_swing (symbol, kotak_trading_symbol, qty, entry_price, opened_at, day, stop_loss) "
                  "VALUES (?, 'XYZ-EQ', 1, 100, 1, '2026-12-23', 90)", (S,))
        c.commit()
        main._news_note_actionable(S, _agg(BAD2), now, c)
        assert main._news_blocks_entry(S, "long") is None  # its own news blocks no entry
        main._news_exit_real_holdings(c, now)
    assert sold.called is exits


def test_sector_news_still_blocks_a_paused_stock(monkeypatch):
    monkeypatch.setattr(main.time, "time", lambda: ts("2026-12-24"))
    monkeypatch.setattr(main, "_news_live_ltp", lambda *a: 100.0)
    monkeypatch.setattr(main, "_news_sector_block_reason", lambda *a, **k: "news_sector_exit/avoid (PSU Banks bear)")
    for d in ("2026-12-22", "2026-12-23"):
        main._news_mark_finding(S, d)
    assert "PSU Banks" in main._news_blocks_entry(S, "long")


def test_seed_from_past_rows_and_the_view(monkeypatch):
    with closing(main.get_db()) as c:
        for sym, days, tag in (("LAURUSLABS.NS", ("22", "23"), None), ("PATANJALI.NS", ("16", "22"), None),
                               ("PATANJALI.NS", ("23",), "news_event__confirmed_all__long__1d__s2_t1p0_h2d__v1"),
                               ("ONEPUB.NS", ("22", "23"), "news_event__confident_solo__long__1d__s2_t1p0_h2d__v1")):
            for d in days:
                c.execute(f"INSERT INTO {'news_paper_variants' if tag else 'news_trades'} (symbol, direction, tag, opened_ts, "
                          "entry_price, stop_price) VALUES (?, 'long', ?, ?, 100, 97)", (sym, tag or "x", ts(f"2026-12-{d}")))
        c.commit()
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 24, 10, 0))
    main._news_pause_seed()
    assert main._news_pause_seed() == 0  # once per process
    monkeypatch.setattr(main.news_signals, "market_and_sector_scores", lambda *a, **k: {"market": {}, "sectors": {}, "headlines": []})
    monkeypatch.setattr(main.news_signals, "feed", lambda n: [])
    d = main.news_monitor_view()
    assert d["paused"] == [{"symbol": s, "until": "2027-01-20"} for s in ("LAURUSLABS.NS", "PATANJALI.NS")]
    assert d["events"] == []  # finding rows are not verdicts
    assert json.dumps(d["paused"]) and "d.paused" in open("static/trade-view5.html").read()


def test_weekend_finding_is_not_a_finding_day():
    step("2026-12-19")  # Saturday
    assert q("SELECT 1 FROM news_signal_events WHERE kind = 'finding'") == []


def test_restart_restores_the_pause_from_the_mirror_copy():
    for d in ("2026-12-22", "2026-12-23"):
        main._news_mark_finding(S, d)
    remote = q("SELECT * FROM news_signal_events")
    assert "news_signal_events" in main._GENERIC_MIRROR_TABLES
    with closing(main.get_db()) as c:
        c.execute("DELETE FROM news_signal_events")  # the disk is wiped; 23-Dec is found again before the restore runs
        c.commit()
        main._news_finding_noted.clear()
        main._news_mark_finding(S, "2026-12-23", c)
        assert main._news_paused(c, S, ts("2026-12-24")) is None
        main._generic_merge_log_table(c, "news_signal_events", remote, main._generic_mirror_table_columns(c, "news_signal_events"))
        assert "until 2027-01-20" in main._news_paused(c, S, ts("2026-12-24"))
        assert c.execute("SELECT COUNT(*) FROM news_signal_events").fetchone()[0] == 2


def test_no_new_trade_before_the_history_is_back(monkeypatch):
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "https://x.invalid")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "t")
    monkeypatch.setattr(main, "_generic_mirror_hydrated", set())
    t = ts("2026-12-24")
    monkeypatch.setattr(main, "APP_PROCESS_STARTED_AT_EPOCH", t - 600)
    assert step("2026-12-24") == []
    monkeypatch.setattr(main, "APP_PROCESS_STARTED_AT_EPOCH", t - 3700)  # never blocks for more than an hour
    assert (S, "long", "open") in step("2026-12-24")
