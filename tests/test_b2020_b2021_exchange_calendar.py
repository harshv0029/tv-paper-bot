"""B-2020 (exchange calendar fetched from NSE, MCX close follows US daylight time) and B-2021 (B-1735: off-hours
missing-SL rows that are an expected exchange purge do not fail the reconcile alarm; MCX rows always do)."""
import datetime as dt
import json
import subprocess

import pytest

import main

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _t(y, mo, d, h, mi):
    return dt.datetime(y, mo, d, h, mi, tzinfo=IST)


@pytest.fixture(autouse=True)
def _clean_feed():
    saved_feed, saved_state = dict(main._exchange_cal_feed), dict(main._exchange_cal_state)
    main._exchange_cal_feed.update(nse=frozenset(), years=frozenset(), fetched_ts=0.0, source="none")
    yield
    main._exchange_cal_feed.clear(); main._exchange_cal_feed.update(saved_feed)
    main._exchange_cal_state.clear(); main._exchange_cal_state.update(saved_state)


def _payload(days):
    return {"CM": [{"tradingDate": dt.date.fromisoformat(d).strftime("%d-%b-%Y"), "description": "x"} for d in days]}


DAYS_2028 = ["2028-01-26", "2028-03-22", "2028-04-14", "2028-08-15", "2028-10-02", "2028-12-25"]


# ---- B-2020: feed parse and merge ----
def test_parse_rejects_garbled_payload():
    assert main._exchange_cal_parse(None) is None
    assert main._exchange_cal_parse({"CM": [{"tradingDate": "26-Jan-2028"}]}) is None  # too few rows
    assert main._exchange_cal_parse({"CM": [{"tradingDate": "bad"}] * 6}) is None
    p = main._exchange_cal_parse(_payload(DAYS_2028))
    assert p["years"] == {"2028"} and "2028-01-26" in p["nse"]


def test_static_only_until_feed_arrives():
    assert main.nse_holiday("2026-12-25")
    assert not main.nse_holiday("2028-01-26")  # static list ends with 2027 (B-2216)


def test_feed_covers_a_year_static_does_not():
    main._exchange_cal_apply(main._exchange_cal_parse(_payload(DAYS_2028)), "nse")
    assert main.nse_holiday("2028-01-26") and main.nse_holiday(dt.date(2028, 12, 25))
    assert not main.nse_holiday("2028-01-27")
    assert main.nse_holiday("2026-12-25")  # 2026 not in the feed: static decides


def test_disagreement_means_open():
    # Feed for 2026 omits 25-Dec and adds 30-Dec: both are disagreements, so both read as open.
    main._exchange_cal_apply(main._exchange_cal_parse(_payload(
        ["2026-10-20", "2026-11-10", "2026-11-24", "2026-12-30", "2026-01-26"])), "nse")
    assert not main.nse_holiday("2026-12-25")
    assert not main.nse_holiday("2026-12-30")
    assert main.nse_holiday("2026-11-24")


def test_calendar_helpers_read_merged_calendar():
    main._exchange_cal_apply(main._exchange_cal_parse(_payload(DAYS_2028)), "nse")
    assert not main._nse_calendar_trading_day(dt.date(2028, 1, 26))
    assert not main._nse_regular_open_day(_t(2028, 1, 26, 9, 0))
    assert not main.category_market_open("buy", _t(2028, 1, 26, 10, 0))
    assert main.category_market_open("buy", _t(2028, 1, 27, 10, 0))


def test_refresh_success_mirrors_in_hours_only():
    sets = []
    out = main._exchange_cal_refresh(fetch=lambda: _payload(DAYS_2028), upstash_set=lambda k, v: sets.append((k, v)),
                                     in_hours=lambda: False)
    assert out == "nse" and main._exchange_cal_feed["source"] == "nse" and sets == []
    main._exchange_cal_feed.update(nse=frozenset(), years=frozenset())
    main._exchange_cal_refresh(fetch=lambda: _payload(DAYS_2028), upstash_set=lambda k, v: sets.append((k, v)),
                               in_hours=lambda: True)
    assert sets and sets[0][0] == main.EXCHANGE_CAL_FEED_KEY and "2028-01-26" in json.loads(sets[0][1])["nse"]


def test_refresh_failure_restores_mirror_then_static():
    def boom():
        raise OSError("blocked")
    doc = json.dumps({"nse": DAYS_2028, "fetched_ts": 1.0})
    assert main._exchange_cal_refresh(fetch=boom, upstash_get=lambda k: doc, in_hours=lambda: True) == "upstash"
    assert main.nse_holiday("2028-01-26") and main._exchange_cal_state["last_error"]
    main._exchange_cal_feed.update(nse=frozenset(), years=frozenset(), fetched_ts=0.0, source="none")
    assert main._exchange_cal_refresh(fetch=boom, upstash_get=lambda k: doc, in_hours=lambda: False) == "static"
    assert not main.nse_holiday("2028-01-26")  # off-hours: no Upstash call, static only


def test_refresh_due_schedule():
    n = _t(2028, 1, 27, 10, 0)
    assert main._exchange_cal_refresh_due(n, now_ts=10_000.0)  # never fetched
    main._exchange_cal_apply({"nse": frozenset(), "years": frozenset()}, "nse", ts=10_000.0)
    main._exchange_cal_state["last_try_ts"] = 10_000.0
    assert not main._exchange_cal_refresh_due(n, now_ts=10_000.0 + 29 * 60)
    assert main._exchange_cal_refresh_due(n, now_ts=10_000.0 + 31 * 60)  # in session: every 30 min
    night = _t(2028, 1, 27, 22, 0)
    assert not main._exchange_cal_refresh_due(night, now_ts=10_000.0 + 31 * 60)  # off hours: every 12 h


# ---- B-2020: MCX close follows US daylight time ----
def test_mcx_close_min_winter_summer_and_boundaries():
    assert main.mcx_close_min(dt.date(2026, 12, 15)) == 23 * 60 + 30
    assert main.mcx_close_min(dt.date(2027, 7, 15)) == 23 * 60 + 55
    assert main.mcx_close_min(dt.date(2027, 3, 13)) == 23 * 60 + 30   # day before the second Sunday of March
    assert main.mcx_close_min(dt.date(2027, 3, 14)) == 23 * 60 + 55
    assert main.mcx_close_min(dt.date(2027, 11, 6)) == 23 * 60 + 55
    assert main.mcx_close_min(dt.date(2027, 11, 7)) == 23 * 60 + 30   # first Sunday of November


def test_commodity_session_and_single_leg_minutes_follow_close():
    assert not main.category_market_open("commodity", _t(2026, 12, 15, 23, 40))
    assert main.category_market_open("commodity", _t(2027, 7, 15, 23, 40))
    # conftest stubs _single_leg_entry_closed/_must_exit_today outside test_b1951*; the minute helpers they call:
    assert main._single_leg_mcx_cutoff_min(_t(2026, 12, 15, 12, 0)) == 23 * 60
    assert main._single_leg_mcx_exit_min(_t(2026, 12, 15, 12, 0)) == 23 * 60 + 10
    assert main._single_leg_mcx_cutoff_min(_t(2027, 7, 15, 12, 0)) == 23 * 60 + 25
    assert main._single_leg_mcx_exit_min(_t(2027, 7, 15, 12, 0)) == 23 * 60 + 35
    src = open("main.py").read()
    assert "return m >= (_single_leg_mcx_cutoff_min(now) if _single_leg_is_mcx(segment)" in src
    assert "return m >= (_single_leg_mcx_exit_min(now) if _single_leg_is_mcx(row[" in src
    assert main._exit_timing_mcx_deadline(dt.date(2026, 12, 15)) == dt.time(23, 20)
    assert main._exit_timing_mcx_deadline(dt.date(2027, 7, 15)) == dt.time(23, 45)


def test_purge_window_on_nse_holiday(monkeypatch):
    monkeypatch.setattr(main, "_tick_open_override", lambda *a, **k: False)
    assert main._exchange_purge_window(_t(2026, 12, 25, 10, 0))      # Christmas: closed all day
    assert not main._exchange_purge_window(_t(2026, 12, 24, 10, 0))  # regular day in session


# ---- B-2021: alarm split ----
def _open(seg, prod="CNC"):
    return {"qty": 1, "is_short": False, "raw": {"exSeg": seg, "prod": prod}}


def test_nse_row_after_cas_is_expected(monkeypatch):
    monkeypatch.setattr(main, "_tick_open_override", lambda *a, **k: False)
    k = {"ABC-EQ": _open("nse_cm")}
    r = main._unprotected_alarm_split([{"kotak_trading_symbol": "ABC-EQ", "qty": 1, "is_short": False}], [], k,
                                      now_ist=_t(2026, 12, 16, 17, 31))
    assert r["unprotected_positions_alarm_count"] == 0 and r["unprotected_expected_purge_count"] == 1


def test_nse_row_in_session_is_alarm(monkeypatch):
    monkeypatch.setattr(main, "_tick_open_override", lambda *a, **k: False)
    k = {"ABC-EQ": _open("nse_cm")}
    r = main._unprotected_alarm_split([{"kotak_trading_symbol": "ABC-EQ", "qty": 1, "is_short": False}],
                                      [{"kotak_trading_symbol": "XYZ-EQ", "qty": 2, "is_short": False}], k,
                                      now_ist=_t(2026, 12, 16, 10, 0))
    assert r["unprotected_positions_alarm_count"] == 1 and r["holdings_unprotected_alarm_count"] == 1
    assert r["unprotected_alarm_count"] == 2


def test_mcx_row_always_alarm_and_intraday_after_close(monkeypatch):
    monkeypatch.setattr(main, "_tick_open_override", lambda *a, **k: False)
    k = {"CRUDE": _open("mcx_fo", "NRML")}
    row = [{"kotak_trading_symbol": "CRUDE", "qty": 1, "is_short": False}]
    assert main._unprotected_alarm_split(row, [], k, now_ist=_t(2026, 12, 16, 23, 0))[
        "unprotected_positions_alarm_count"] == 1
    k2 = {"GOLDM": _open("mcx_fo", "MIS")}  # has an SL but is intraday and still open after the 23:30 close
    r = main._unprotected_alarm_split([], [], k2, now_ist=_t(2026, 12, 16, 23, 45))
    assert r["mcx_intraday_after_close"][0]["kotak_trading_symbol"] == "GOLDM"
    assert r["unprotected_positions_alarm_count"] == 1
    assert main._unprotected_alarm_split([], [], k2, now_ist=_t(2026, 12, 16, 22, 0))["unprotected_alarm_count"] == 0


def test_split_safe_never_raises(monkeypatch):
    monkeypatch.setattr(main, "_unprotected_alarm_split", lambda *a, **k: 1 / 0)
    assert main._unprotected_alarm_split_safe([], [], {}) == {}


def test_reconcile_returns_split_fields():
    import inspect
    src = inspect.getsource(main._reconcile_real_positions_core)
    assert "_unprotected_alarm_split_safe(unprotected, holdings_unprotected, kotak_open_by_trdsym)" in src


def _jq(expr, doc):
    return subprocess.run(["jq", "-r", expr], input=json.dumps(doc), capture_output=True, text=True,
                          check=True).stdout.strip()


@pytest.mark.parametrize("wf,needle", [
    (".github/workflows/kotak-reconcile.yml", ".unprotected_positions_alarm_count // .unprotected_positions_count // 0"),
    (".github/workflows/swing-daily-tracker.yml", ".unprotected_positions_alarm_count // .unprotected_positions_count // 0"),
    (".github/workflows/swing-daily-tracker.yml",
     ".holdings_unprotected_alarm_count // ((.holdings_unprotected // []) | length)"),
])
def test_workflows_fail_on_alarm_count_with_fallback(wf, needle):
    assert needle in open(wf).read()


def test_jq_alarm_expressions():
    expr = ".unprotected_positions_alarm_count // .unprotected_positions_count // 0"
    assert _jq(expr, {"unprotected_positions_count": 2, "unprotected_positions_alarm_count": 0}) == "0"
    assert _jq(expr, {"unprotected_positions_count": 2}) == "2"  # old server: raw count
    syms = ('[(.unprotected_positions_annotated // .unprotected_positions)[] | select((.expected_purge // false) | not)'
            ' | .kotak_trading_symbol] + [(.mcx_intraday_after_close // [])[] | .kotak_trading_symbol + " (MCX intraday'
            ' open after close)"] | join(", ")')
    assert syms in open(".github/workflows/kotak-reconcile.yml").read()
    doc = {"unprotected_positions": [{"kotak_trading_symbol": "A"}, {"kotak_trading_symbol": "B"}],
           "unprotected_positions_annotated": [{"kotak_trading_symbol": "A", "expected_purge": True},
                                               {"kotak_trading_symbol": "B", "expected_purge": False}],
           "mcx_intraday_after_close": [{"kotak_trading_symbol": "C"}]}
    assert _jq(syms, doc) == "B, C (MCX intraday open after close)"
    assert _jq(syms, {"unprotected_positions": [{"kotak_trading_symbol": "A"}]}) == "A"


def test_scheduler_hook_off_in_tests_and_wired():
    assert main._exchange_cal_maybe_refresh_bg() is False
    import inspect
    assert "_exchange_cal_maybe_refresh_bg()" in inspect.getsource(main._scheduler_tick)
