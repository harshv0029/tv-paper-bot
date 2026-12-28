"""B-2200: every wired strategy has a stored reason for not trading; the record can never touch a scan or an order."""
import datetime as dt
import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import re

import pytest

import main
import strategy_remarks as sr

DAY = "2026-12-24"  # Thursday, NSE and MCX open
NOW = dt.datetime(2026, 12, 24, 11, 0, tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30)))


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    monkeypatch.setattr(main, "ist_now", lambda: NOW)
    monkeypatch.setattr(main, "is_nse_trading_day", lambda d=None: True)
    main._strategy_scan_counts.clear()
    sr.reset()
    yield
    sr.reset()


def _rows(**k):
    with closing(main.get_db()) as c:
        return [r for r in sr.rows(c, DAY) if all(r[a] == b for a, b in k.items())]


def _flush():
    return sr.flush(main.get_db, DAY, "2026-11-24")


def _tag(engine):
    return next(t for t, e in main._remarks_wired_tags().items() if e == engine and t not in main._REMARK_ALIASES)


def test_adds_up_in_memory_and_writes_one_row():
    for s in ("A.NS", "B.NS", "A.NS"):
        sr.note(DAY, "t1", "swing", "skipped_x", s)
    assert _rows()[0]["count"] == 3 and _flush() == 1
    sr.note(DAY, "t1", "swing", "skipped_x", "C.NS")
    _flush()
    (r,) = _rows()
    assert (r["count"], r["symbols"], r["last_symbol"]) == (4, 3, "C.NS")


@pytest.mark.parametrize("text", ["usable Rs 12,345.67 needs Rs.99", "order id 251224000123456 failed", "account-AB12C rejected",
                                  "client code XY1234 bad", "qty 3 @ 1450.5", "abcd1234-ab12-0000-1111-222233334444"])
def test_no_money_figure_and_no_id_is_ever_stored(text):
    import re
    out = sr.scrub(text)
    assert not re.search(r"\d", out), out


@pytest.mark.parametrize("engine", ["buy", "short", "swing", "swing_short", "news", "index", "commodity", "view6", "view7",
                                    "view8_9", "index_swing_options"])
def test_no_wired_strategy_is_silent_in_any_engine(engine):
    with closing(main.get_db()) as c:
        rows = main._strategy_remarks_all(c, DAY)
    mine = {t for t, e in main._remarks_wired_tags().items() if e == engine}
    assert mine and mine <= {r["tag"] for r in rows if r["reason"]}


def test_not_scanned_scanned_and_engine_reason():
    tag, idx = _tag("swing"), _tag("index")
    main._record_strategy_scan(tag)
    main._remark(None, "index", "paper_table_not_restored")
    out = {r["tag"]: r for r in main.strategy_remarks_endpoint(day=DAY, tag="", reason="s", limit=5000)["rows"]}
    with closing(main.get_db()) as c:
        out = {r["tag"]: r for r in main._strategy_remarks_all(c, DAY)}
    assert out[tag]["reason"] == "scanned_no_signal" and out[tag]["count"] == 1
    assert out[idx]["reason"] == "not_scanned_paper_table_not_restored"
    assert out["orb-swing-gap-and-go"]["reason"] == "not_scanned_old_name"
    assert out["starc__fade__long__1d__atr6_h20__v1"]["reason"] == "not_scanned_exit_only"


def test_market_closed_day_is_said_for_shares_and_commodity(monkeypatch):
    monkeypatch.setattr(main, "is_nse_trading_day", lambda d=None: False)
    sat = "2026-12-26"
    for e in ("swing", "commodity"):
        assert main._remark_not_scanned_why(_tag(e), e, sat, [], NOW)[0] == "market_closed"
    assert main._remark_not_scanned_why(_tag("commodity"), "commodity", DAY, [], NOW)[0] != "market_closed"


@pytest.mark.parametrize("side,strategy,engine", [
    ("B", "orb-universal-score", "buy"), ("S", "orb-range-short", "short"), ("B", "gap_and_go", "swing"),
    ("B", "news_event__confirmed__long__1d__v1", "news")])
def test_every_skipped_share_entry_is_a_remark(side, strategy, engine):
    with closing(main.get_db()) as c:
        for _ in range(2):  # the second one is not written to real_trades (B-1533) but is still counted here
            main._log_real_attempt(c, "ABC.NS", side, "skipped_insufficient_real_qty", strategy=strategy, detail="usable Rs 9000")
        main._log_real_attempt(c, "ABC.NS", side, "skipped_x", strategy=strategy, leg="exit")
    (r,) = _rows(tag=strategy)
    assert (r["engine"], r["reason"], r["count"], r["last_symbol"]) == (engine, "skipped_insufficient_real_qty", 2, "ABC.NS")
    assert "9000" not in r["detail"]


@pytest.mark.parametrize("engine,prefix", [("commodity", main.MCX_IP_REAL_PREFIX), ("index", main.IDX_IP_REAL_PREFIX)])
def test_option_leg_skip_is_filed_under_the_strategy(engine, prefix):
    tag = _tag(engine) if engine == "index" else next(iter(main._MCX_IP_REAL_CELLS))
    with closing(main.get_db()) as c:
        main._log_real_fo_attempt(c, "X:CALL", "B", "skipped_switch_off", detail=f"strategy_tag={tag}; more")
        main._log_real_fo_attempt(c, "X:CALL", "B", "skipped_over_budget", detail=f"strategy_tag={prefix}{tag}")
        main._log_real_fo_attempt(c, "X:CALL", "S", "sl_failed", detail=f"strategy_tag={tag}")
    assert {r["reason"] for r in _rows(tag=tag, engine=engine)} == {"skipped_switch_off", "skipped_over_budget"}


def test_leg_already_open_names_the_strategy_that_was_refused(monkeypatch):
    """B-2199 (b): this skip row carries no strategy in its detail; the remark takes it from the running call."""
    monkeypatch.setattr(main, "_commodity_option_paper_only", lambda tag: None)  # B-2227: the leg check comes after the paper-only rule
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "_is_strategy_viable_for_real_money", lambda t: True)
    sym, u = "CL=F", main._REAL_OPTION_UNDERLYING["CL=F"]
    tag = next(iter(main._MCX_IP_REAL_CELLS))
    with closing(main.get_db()) as c:
        cols = {r[1]: r for r in c.execute("PRAGMA table_info(real_fo_positions)")}
        need = {n: (0 if "TEXT" not in (r[2] or "").upper() else "x") for n, r in cols.items() if r[3] and not r[5]}
        need["leg_key"] = f"{u}:CALL"
        c.execute(f"INSERT INTO real_fo_positions ({','.join(need)}) VALUES ({','.join('?' * len(need))})", tuple(need.values()))
        main._maybe_place_real_fo_option_entry(c, sym, 100.0, tag, "call")
    assert {r["reason"] for r in _rows(tag=tag)} == {"paper_opened", "skipped_already_open"}


def test_view6_real_skip_is_filed_under_its_strategy(monkeypatch):
    v = main.FNO_MOMO_VARIANTS[0]
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: False)
    with closing(main.get_db()) as c:
        assert main._fno_v6_real_entry(c, v["tag"], v, {"contract": "K"}) == "real_fo_off"

        @main._remark_leg_tag(4)
        def buy(conn, leg_key, u, contract, tag):
            main._log_real_fo_attempt(conn, leg_key, "B", "skipped_spread_too_wide", detail="no name here")
        buy(c, "K", "NIFTY", {}, v["tag"])
    assert {(r["engine"], r["reason"]) for r in _rows(tag=v["tag"])} == {
        ("view6", "skipped_real_fo_off"), ("view6", "skipped_spread_too_wide")}


def test_b2236_retry_of_the_same_swing_paper_trade_is_not_a_new_trade():
    @main._remark_real_mirror(None, 5, one_a_day=True)
    def swing(conn, symbol, qty, px, sl, strategy):
        return symbol
    for s in ("A.NS", "A.NS", "B.NS", "A.NS"):
        assert swing(None, s, 1, 2.0, 1.0, "gap_and_go") == s  # every call still goes through
    got = {r["reason"]: r["count"] for r in _rows(tag="gap_and_go")}
    assert got["paper_opened"] == 2 and got["real_entry_retried"] == 2

    @main._remark_real_mirror(None, 5)
    def other(conn, symbol, qty, px, sl, strategy):
        return None
    for _ in range(2):  # other engines can open a second real trade the same day
        other(None, "C.NS", 1, 2.0, 1.0, "gap_and_go")
    assert {r["reason"]: r["count"] for r in _rows(tag="gap_and_go")}["paper_opened"] == 4


def test_b2236_only_the_two_swing_entries_count_one_trade_a_day():
    src = open(main.__file__, encoding="utf-8").read()
    marked = re.findall(r"@_remark_real_mirror\([^\n]*one_a_day=True\)[^\n]*\ndef (\w+)", src)
    assert marked == ["_maybe_place_real_swing_entry", "_maybe_place_real_swing_short_entry"]


def test_real_mirror_that_returns_without_a_word_is_said():
    calls = []

    @main._remark_real_mirror(None, 5)
    def fake(conn, symbol, qty, px, sl, strategy):
        calls.append(symbol)
        return 7
    assert fake(None, "A.NS", 1, 2.0, 1.0, "gap_and_go") == 7 and calls == ["A.NS"]
    assert {r["reason"] for r in _rows(tag="gap_and_go")} == {
        "paper_opened", "no_real_order_real_trading_switch_off_or_not_covered"}

    @main._remark_real_mirror(None, 5)
    def broken(conn, symbol, qty, px, sl, strategy):
        raise ValueError("boom")
    with pytest.raises(ValueError):
        broken(None, "A.NS", 1, 2.0, 1.0, "gap_and_go")
    assert _rows(tag="gap_and_go", reason="error_ValueError")


def test_blocked_by_position_and_gate_closed_and_signal_error():
    tag = _tag("swing")
    tok = main._current_scan_symbol.set("HELD.NS")
    try:
        main._scan_cell(tag, lambda: {"x": 1}, blocked=True)
        main._scan_cell(tag, lambda: 1 / 0)
        main._record_blocked_trigger(tag)
    finally:
        main._current_scan_symbol.reset(tok)
    assert {r["reason"]: r["last_symbol"] for r in _rows(tag=tag) if r["reason"] != "scanned"} == {
        "blocked_by_position": "HELD.NS", "error_ZeroDivisionError": "HELD.NS",
        "signal_blocked_viability_gate_closed": "HELD.NS"}


@pytest.mark.parametrize("mod,engine", [("mcx", "commodity"), ("idx", "index")])
def test_index_and_commodity_engines_count_scans_and_missing_data(monkeypatch, mod, engine):
    lib = main._mcx_ip if mod == "mcx" else main._idx_ip
    cell = dict(lib.load_cells()[0])
    bad = dict(cell, tag="other", symbol="NONE")
    monkeypatch.setattr(lib, "load_cells", lambda: [cell, bad])
    monkeypatch.setattr(main, f"_{mod.upper()}_IP_SPECS", {})
    monkeypatch.setattr(main, f"_{mod.upper()}_IP_SEEN", {})
    monkeypatch.setattr(lib, "evaluate", lambda specs, c, comp: (False, comp, None))
    if cell["family"] == "chan_gap":
        cell["family"] = "x"
    import pandas as pd
    idx = pd.date_range("2026-01-01", periods=600, freq="1D")
    df = pd.DataFrame({k: 1.0 for k in ("Open", "High", "Low", "Close", "Volume")}, index=idx)
    df = df[df.index < "2026-12-24"]
    monkeypatch.setattr(main, f"_{mod}_ip_completed", lambda full, tf, now: full.iloc[:-1])
    frames = {(cell["symbol"], cell["tf"]): df, ("NONE", cell["tf"]): None}
    with closing(main.get_db()) as c:
        getattr(main, f"_{mod}_ip_step")(c, now=NOW, frames=frames)
        getattr(main, f"_{mod}_ip_step")(c, now=NOW, frames=frames)
    assert [(r["reason"], r["count"]) for r in _rows(tag=cell["tag"], engine=engine)] == [("scanned", 1)]
    assert [r["reason"] for r in _rows(tag="other")] == ["data_missing"]
    assert sr.scans_today(cell["tag"], DAY) == 1


def test_views_6_to_9_and_index_swing_options():
    v6, ix, v7 = main.FNO_MOMO_VARIANTS[0]["tag"], main.IDXOPT_TAGS[0], main._fml.VARIANTS[0]["tag"]
    with closing(main.get_db()) as c:
        main._fno_momo_scan_log(c, v6, DAY, {"ts": 1.0, "skip": "skipped_sentiment_disagrees"})
        main._fno_momo_scan_log(c, ix, DAY, {"ts": 1.0, "entered": True, "candidate": {"contract": "K"}})
    main._fno_ml_skip(v7, "NIFTY skipped_vix_high", 1.0)
    main._FNO_FUT_NOW["tag"] = "gap_and_go"
    try:
        main._fno_fut_skip(("swing", "ABC.NS", 1), "skipped_no_fno", "x")
    finally:
        main._FNO_FUT_NOW["tag"] = None
    got = {(r["tag"], r["engine"], r["reason"], r["last_symbol"]) for r in _rows()}
    assert got == {(v6, "view6", "skipped_sentiment_disagrees", None), (ix, "index_swing_options", "paper_opened", "K"),
                   (v7, "view7", "skipped_vix_high", "NIFTY"), ("gap_and_go", "view8_9", "skipped_no_fno", "ABC.NS")}


def test_one_hour_cells_are_counted_at_their_daily_check(monkeypatch):
    """B-2199 (c): the daily pass checks these 1h cells on every stock, but only an armed stock was ever counted."""
    monkeypatch.setattr(main, "_b2063_first_session", lambda df, today: "2026-12-23")
    monkeypatch.setattr(main, "b2063_daily_fired", lambda *a: False)
    main._b2063_arm(SimpleNamespace(), "A.NS", DAY, 1.0)
    part_b = [t for t, c in main.B2063_CELLS.items() if c["part"] == "B"]
    assert part_b and all(main._strategy_scan_counts[t] == 1 for t in part_b) and "A.NS" not in main._B2063_ARMED


def test_b2063_cells_say_when_a_held_stock_kept_them_out(monkeypatch):
    monkeypatch.setattr(main, "_scan_cell", lambda *a, **k: None)
    main._scan_only_swing_long_cells(None, count=True, evaluate=True, symbol="HELD.NS")
    main._scan_only_swing_long_cells(None, count=False, evaluate=False, symbol="FREE.NS")
    got = _rows(reason="not_checked_stock_already_held_or_traded_today")
    assert {r["tag"] for r in got} == set(main.B2063_CELLS) and {r["last_symbol"] for r in got} == {"HELD.NS"}


def test_a_failing_remark_write_never_blocks_a_scan_or_an_order(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("remarks down")
    monkeypatch.setattr(main._srm, "note", boom)
    monkeypatch.setattr(main._srm, "scans_today", lambda *a: 0)
    tag = _tag("swing")
    assert main._scan_cell(tag, lambda: "sig", blocked=True) == "sig" and main._strategy_scan_counts[tag] == 1
    with closing(main.get_db()) as c:
        main._log_real_attempt(c, "A.NS", "B", "placed", strategy=tag)
        assert c.execute("SELECT COUNT(*) FROM real_trades").fetchone()[0] == 1

    @main._remark_real_mirror(None, 5)
    def order(conn, symbol, qty, px, sl, strategy):
        return "placed"
    assert order(None, "A.NS", 1, 2.0, 1.0, tag) == "placed"


def test_a_failed_database_write_keeps_the_sums():
    sr.note(DAY, "t", "swing", "skipped_x", n=5)

    def dead():
        raise sqlite3.OperationalError("database is locked")
    assert sr.flush(dead, DAY, "2026-11-24") == 0 and sr.STATE["flush_errors"] == 1
    sr.note(DAY, "t", "swing", "skipped_x", n=2)
    _flush()
    assert _rows()[0]["count"] == 7


def test_restore_after_a_wiped_disk(monkeypatch):
    """The day files on state-sync bring back today and older days; counting goes on from there."""
    idx = _tag("index")
    sr.note(DAY, idx, "index", "scanned", n=9)
    sr.note(DAY, "t", "swing", "skipped_x", "A.NS", "why")
    old = "2026-12-22"
    sr.note(old, idx, "index", "scanned", n=4)
    _flush()
    store, puts = {}, []
    monkeypatch.setenv("GITHUB_SYNC_TOKEN", "x")

    def get(url, **k):
        day = url.rsplit("/", 1)[1][:-5]
        if "raw.github" in url:
            body = store.get(day)
            return SimpleNamespace(status_code=200 if body else 404, json=lambda: json.loads(body), raise_for_status=lambda: None)
        return SimpleNamespace(status_code=404, json=dict, raise_for_status=lambda: None)

    def put(url, json=None, **k):
        import base64
        assert json["branch"] == "state-sync"
        store[url.rsplit("/", 1)[1][:-5]] = base64.b64decode(json["content"]).decode()
        puts.append(url)
        return SimpleNamespace(raise_for_status=lambda: None)
    monkeypatch.setattr(main, "requests", SimpleNamespace(get=get, put=put))
    main._remark_push_hash.clear()
    assert main._remarks_git_push(DAY) is False  # never before the restore: a wiped table must not replace the git copy
    sr.STATE["restored"] = True
    assert main._remarks_git_push(DAY) and main._remarks_git_push(old) and not main._remarks_git_push(DAY)
    with closing(main.get_db()) as c:
        c.execute("DELETE FROM strategy_remarks")
        c.commit()
    sr.reset()
    assert main._remarks_git_restore()
    assert sr.scans_today(idx, DAY) == 9
    sr.note(DAY, "t", "swing", "skipped_x", "B.NS")
    _flush()
    assert {(r["tag"], r["count"]) for r in _rows()} == {(idx, 9), ("t", 2)}
    with closing(main.get_db()) as c:
        assert [(r["tag"], r["count"]) for r in sr.rows(c, old)] == [(idx, 4)]


def test_old_days_are_packed_and_dropped_after_30_days():
    for d in ("2026-11-20", "2026-12-23"):
        for t in ("a", "b"):
            sr.note(d, t, "index", "scanned", n=3)
    sr.note(DAY, "a", "index", "scanned")
    _flush()
    with closing(main.get_db()) as c:
        got = [(r[0], r[1], r[2]) for r in c.execute("SELECT day, reason, count FROM strategy_remarks ORDER BY day")]
        assert got == [("2026-12-23", "scanned_packed", 2), (DAY, "scanned", 1)]
        assert {(r["tag"], r["count"]) for r in sr.rows(c, "2026-12-23")} == {("a", 3), ("b", 3)}


def test_tick_writes_every_five_minutes_and_never_raises(monkeypatch):
    sr.note(DAY, "t", "swing", "skipped_x")
    main._remarks_tick(1000.0)
    assert sr.STATE["last_flush_rows"] == 1
    monkeypatch.setattr(main._srm, "flush", lambda *a: 1 / 0)
    main._remarks_tick(1e12)
    assert "ZeroDivisionError" in sr.STATE["last_error"]


def test_no_trading_rule_reads_the_remarks():
    import ast
    reads = {"rows", "scans_today", "STATE", "_strategy_remarks_all", "_remark_not_scanned_why"}
    users = set()
    for fn in ast.walk(ast.parse(open(main.__file__).read())):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for n in ast.walk(fn):
                if (isinstance(n, ast.Attribute) and getattr(n.value, "id", "") == "_srm" and n.attr in reads) or (
                        isinstance(n, ast.Name) and n.id in reads and n.id.startswith("_")):
                    users.add(fn.name)
    assert users == {"_remark_no_new_bar", "_remarks_git_restore", "_remarks_git_push", "_remarks_tick",
                     "_strategy_remarks_all", "strategy_remarks_endpoint", "_strategy_scan_activity_compute"}
    assert main.strategy_remarks_endpoint(day=DAY, limit=3)["shown"] == 3
    with pytest.raises(main.HTTPException):
        main.strategy_remarks_endpoint(day="x")


def test_the_list_never_scans_the_registry_per_strategy_b2231(monkeypatch):
    # one registry search a rule (10,000 rules x 139,000 rows) held the server for about 10 minutes
    def boom(_):
        raise AssertionError("registry searched per strategy")
    monkeypatch.setattr(main, "_mcx_replay_clears_floor", boom)
    main._remark(None, "index", "x")
    with closing(main.get_db()) as c:
        rows = main._strategy_remarks_all(c, DAY)
    below = {r["tag"] for r in rows if r["reason"] == "not_scanned_replay_below_floor"}
    monkeypatch.undo()
    assert below and not any(main._mcx_replay_clears_floor(t) for t in sorted(below)[:20])
