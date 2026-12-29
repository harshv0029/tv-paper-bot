"""B-2196 no new long shares after a split / bonus, B-2105 lost closed trades put back, B-1269 gold option value (quoted per
10 g), B-2228 versions and option contract check on /health."""
import datetime as dt
import json

import pytest

import main
import nse_fo_chain as n

DAY = dt.date(2026, 12, 28)


@pytest.fixture
def conn(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    with main.closing(main.get_db()) as c:
        yield c


def _acts(ex, f, checked=True):
    return lambda *a: {"events": [{"ex_date": ex, "factor": f}] if ex else [], "checked": checked, "errors": []}


def test_split_closes_new_buys_for_20_sessions_only(conn):
    f = main._recent_split_refusal
    assert "split / bonus on 2026-12-18" in f(conn, "ABC.NS", DAY, _acts(dt.date(2026, 12, 18), 0.5))
    assert f(conn, "ABC.NS", DAY, _acts(dt.date(2026, 11, 20), 0.5)) is None  # more than 20 sessions ago
    assert f(conn, "ABC.NS", DAY, _acts(dt.date(2026, 12, 18), 10.0)) is None  # a consolidation
    assert f(conn, "ABC.NS", DAY, _acts(None, 1)) is None
    assert f(conn, "ABC.NS", DAY, _acts(None, 1, checked=False)) is None  # unreadable never blocks

    def boom(*a):
        raise RuntimeError("x")
    assert f(conn, "ABC.NS", DAY, boom) is None


def test_split_edge_is_exactly_20_sessions(conn):
    ex = dt.date(2026, 11, 26)
    last = [d for d in (ex + dt.timedelta(days=i) for i in range(45))
            if main._recent_split_refusal(conn, "ABC.NS", d, _acts(ex, 0.5))][-1]
    assert main._add_nse_trading_days(last.isoformat(), 1) <= main._add_nse_trading_days(ex.isoformat(), 20)
    assert main._add_nse_trading_days(ex.isoformat(), 19) <= last.isoformat()


def test_both_long_share_paths_ask_and_shorts_do_not():
    import inspect
    for fn in (main._maybe_place_real_entry, main._maybe_place_real_swing_entry):
        assert "_recent_split_refusal(" in inspect.getsource(fn)
    for name in dir(main):
        if "short" in name and name.startswith("_maybe_place_real"):
            assert "_recent_split_refusal(" not in inspect.getsource(getattr(main, name)), name


def _reset(monkeypatch):
    monkeypatch.setattr(main, "_CLOSED_BACKFILL_DONE", [False])
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "")
    monkeypatch.setattr(main, "_git_tier_hydrated", {"real_closed_trades"})


def test_lost_trades_come_back_once_and_never_twice(conn, monkeypatch):
    _reset(monkeypatch)
    rows = json.load(open(main.CLOSED_TRADES_BACKFILL_FILE))["rows"]
    assert len(rows) == 23 and all(r["exit_price"] and r["net_ret_pct"] is not None for r in rows)
    assert {r["exit_day"] for r in rows} <= {"2026-12-17", "2026-12-18", "2026-12-21", "2026-12-22"}
    r = rows[0]  # one is already there, saved by the bot under another opening time
    conn.execute("INSERT INTO real_closed_trades (src_table, direction, strategy_tag, kotak_trading_symbol, qty, entry_price, opened_at, "
                 "deleted_ts, status, exit_day) VALUES (?,?,?,?,?,?,?,?,?,?)", (r["src_table"], r["direction"], r["strategy_tag"],
                 r["kotak_trading_symbol"], r["qty"], r["entry_price"], 5.0, 6.0, "resolved", r["exit_day"]))
    assert main._load_closed_trades_backfill(conn) == 22
    monkeypatch.setattr(main, "_CLOSED_BACKFILL_DONE", [False])
    assert main._load_closed_trades_backfill(conn) == 0
    assert conn.execute("SELECT COUNT(*) FROM real_closed_trades").fetchone()[0] == 23


def test_lost_trades_wait_for_the_restore(conn, monkeypatch):
    _reset(monkeypatch)
    monkeypatch.setattr(main, "_git_tier_hydrated", set())
    assert main._load_closed_trades_backfill(conn) == 0 and main._CLOSED_BACKFILL_DONE == [False]


def test_gold_is_quoted_per_10_grams():
    for s, d in (("GOLDM", 10), ("GOLD", 10), ("GOLDM27JAN150000CE", 10), ("GOLD27JAN150000PE", 10), ("GOLDGUINEA", 1), ("GOLDPETAL", 1),
                 ("GOLDBEES-EQ", 1), ("GOLDIAM-EQ", 1), ("SILVERM", 1), ("NATGASMINI21JAN27330CE", 1), ("NIFTY26DEC26000CE", 1), (None, 1)):
        assert n.quote_div(s) == d == main._fo_quote_div(s), s


def _row(sym, exp="26Jan2027", strike=None, lot=65, ot=None):
    k = strike if strike is not None else 2600000
    return {"pSymbolName": "NIFTY", "pTrdSymbol": sym, "pExpiryDate": exp, "dStrikePrice;": k, "lLotSize": lot, "pOptionType": ot or sym[-2:]}


@pytest.mark.parametrize("row,bad", [
    (_row("NIFTY27JAN26000CE"), None), (_row("NIFTY27JAN26000CE", strike=26000), "strike 260"), (_row("NIFTY27JAN26000CE", lot=0), "lot 0"),
    (_row("NIFTY27JAN26000CE", ot="PE"), "PE"), (_row("NIFTY27JAN26000CE", exp="26Jan2017"), "nearest expiry"),
    (_row("NIFTY27JAN26000CE", exp="1485388800"), "unreadable")])
def test_contract_check_reads_each_field(monkeypatch, row, bad):
    monkeypatch.setattr(n, "_fo_rows_cache", {("NIFTY", "ce"): (n._ist_date(), 0, [row])})
    why, count = n.contract_check("nse_fo", DAY)
    assert count == 1 and (why is None if bad is None else bad in why)
    assert n.contract_check("bse_fo", DAY) == (None, 0)


def test_contract_check_on_health(monkeypatch):
    monkeypatch.setattr(main, "_CONTRACT_CHECK", {"ok": None, "checked_ist": None, "segments": {}})
    monkeypatch.setattr(main, "_CONTRACT_CHECK_LAST", [0.0])
    got = {"nse_fo": (None, 3), "bse_fo": (None, 0), "mcx_fo": ("X: lot 0", 2)}
    monkeypatch.setattr(n, "contract_check", lambda seg: got[seg])
    main._contract_check_tick()
    assert main._CONTRACT_CHECK["ok"] is False and main._CONTRACT_CHECK["segments"]["bse_fo"] == "not loaded yet"
    got.update(mcx_fo=(None, 2))
    main._CONTRACT_CHECK_LAST[0] = 0.0
    main._contract_check_tick()
    assert main._CONTRACT_CHECK["ok"] is None  # one exchange is still not loaded
    got.update(bse_fo=(None, 1))
    main._CONTRACT_CHECK_LAST[0] = 0.0
    main._contract_check_tick()
    assert main._CONTRACT_CHECK["ok"] is True


def test_versions():
    v = main._package_versions()
    assert v["python"] and v["pandas"] and v["kotakneoapi"]
