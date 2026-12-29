"""B-2201 (user 24-Dec-2026 "Paper only hold will be nullified. Holding should be checked on real money account like Kotak just before
execution"): a stock held only on paper gets its real attempt; the holder ends only with a real position there; Kotak itself has the last word."""
import datetime as dt
import json
import time

import numpy as np
import pandas as pd
import pytest

import kotak_live_feed
import kotak_neo
import kotak_real_orders as kro
import main
import paper_hold as H

S, K = "TST.NS", "TST-EQ"
NOW = dt.datetime(2026, 12, 24, 11, 0)
OLD = {"symbol": S, "strategy": "old_paper", "entry_day": "2026-12-01", "entry_price": 90.0, "initial_stop_loss": 80.0, "gap_low": None, "qty": 5,
       "entry_ts": 1.0, "fx_to_inr": 1.0, "atr_at_entry": 2.0, "running_max_close": 95.0}
VIABLE = {"good_a", "good_b"}


@pytest.fixture
def env(monkeypatch, tmp_path):
    class E:
        book, pos, hold, sent, entry_ok, sl_ok = [], [], [], [], True, True
    e = E()
    e.book, e.pos, e.hold, e.sent = [], [], [], []
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    for n, v in {"ist_now": lambda: NOW, "ist_midnight_epoch": lambda n=None: time.time() - 3600, "is_real_swing_trading_enabled": lambda: True, "is_real_trading_enabled": lambda c=None: True,
                 "_swing_real_entry_session_open": lambda: True, "_nse_equity_market_open_now": lambda *a: True, "_etf_entry_range_ok": lambda s: (True, ""),
                 "_news_gate_entry": lambda *a, **k: False, "_is_strategy_viable_for_real_money": lambda t: t in VIABLE, "swing_entry_cutoff_min": lambda n: 24 * 60,
                 "get_scheduler_capital_inr": lambda: 1e6, "_real_swing_qty_by_risk": lambda *a, **k: 10, "_sector_cap_blocks": lambda *a, **k: None,
                 "_dp_min_notional_block": lambda *a, **k: None, "_dp_charge_verdict": lambda *a, **k: None, "_load_viable_overrides": lambda: None,
                 "_real_loss_budget": lambda c: {"real_pnl_today": 0.0, "ok": True, "detail": None}, "_effective_real_daily_cap_inr": lambda c: 1e6,
                 "_real_entry_risk_fit": lambda loss, r, q: (q, ""), "_flag_real_risk_after_fill": lambda *a, **k: None, "_sync_real_positions_swing_external": lambda c: None,
                 "_sync_signal_state_swing_external": lambda c: None, "sync_generic_tables_external": lambda *a, **k: 0, "_open_trigger_symbols_queued": lambda c: set(),
                 "_swing_position_size": lambda *a, **k: 10, "_fresh_daily_stop_ok": lambda *a, **k: True}.items():
        if hasattr(main, n):
            monkeypatch.setattr(main, n, v)
    monkeypatch.setattr(kotak_live_feed, "get_live_ticks", lambda: {S: {"ltp": 100.0, "trading_symbol": K}})
    monkeypatch.setattr(kotak_neo, "positions", lambda: {"data": e.pos})
    monkeypatch.setattr(kotak_neo, "holdings", lambda: {"data": e.hold})
    monkeypatch.setattr(kotak_neo, "order_report", lambda order_id=None: {"data": e.book})

    def buy(sym, qty, px, **k):
        e.sent.append(("B", sym, qty))
        return {"ok": e.entry_ok, "qty": qty, "fill_price": 100.0, "order_id": "E1", "fill_price_confirmed": True, "detail": "rejected"}
    monkeypatch.setattr(kro, "place_real_entry", buy)
    monkeypatch.setattr(kro, "stop_placeable_for_entry", lambda *a, **k: (True, ""))
    monkeypatch.setattr(kro, "ensure_resting_sl", lambda s, q, t, **k: e.sent.append(("SL", s, t)) or {"ok": e.sl_ok, "order_id": "SL1", "trigger_price": t, "detail": "no"})
    H._LAST_BAR.clear()
    H.BUSY.clear()
    H._WIN.update(no=None, n=0, waits=set(), first=set())
    with main.closing(main.get_db()) as c:
        e.db = c
        H._put(c, "signal_state_swing", OLD)
        main.apply_paper_trade(c, S, "buy", 5, 90.0)
        c.execute("INSERT INTO trades (ts, symbol, action, qty, price, fx_to_inr, strategy, raw_payload) VALUES (1, ?, 'buy', 5, 90, 1, 'swing', '{}')", (S,))
        H._put(c, "swing_exit_variant", {"symbol": S, "entry_day": "2026-12-01", "strategy": "old_paper", "mode": "live", "registry_tag": "x", "updated_at": 1.0})
        c.commit()
        yield e


def sig(entry=100.0, stop=95.0):
    return {"entry_price": entry, "stop_loss": stop, "atr_at_entry": 2.5}


def go(e, *fired):
    return H.swing_daily(main, e.db, S, None, list(fired) or [("good_a", sig())], 1e6, "2026-12-24")


def state(e):
    c = e.db
    q = lambda s: [dict(r) for r in c.execute(s).fetchall()]  # noqa: E731
    return {"paper": q("SELECT * FROM signal_state_swing"), "real": q("SELECT * FROM real_positions_swing"), "book": q("SELECT * FROM positions"),
            "trades": q("SELECT action, qty, price, raw_payload FROM trades ORDER BY id"), "variant": q("SELECT * FROM swing_exit_variant"),
            "open": q(f"SELECT * FROM {H.TABLE}"), "log": [r["status"] for r in q("SELECT status FROM real_trades ORDER BY id")]}


# ------------------------------------------------------------------ swing, daily
def test_paper_holder_ends_with_the_real_fill_and_the_new_trade_owns_the_stock(env):
    assert go(env, ("not_allowed", sig()), ("good_a", sig()), ("good_b", sig())) == "released"
    s = state(env)
    assert [x[0] for x in env.sent] == ["B", "SL"] and s["real"][0]["strategy"] == "good_a" and s["real"][0]["sl_order_id"] == "SL1"   # best first, one only
    assert [p["strategy"] for p in s["paper"]] == ["good_a"] and s["paper"][0]["initial_stop_loss"] == 95.0 and s["open"] == []
    sale = next(t for t in s["trades"] if t["action"] == "sell")
    assert json.loads(sale["raw_payload"])["exit_reason"] == "paper_hold_released" and (sale["qty"], sale["price"]) == (5, 100.0)
    assert s["book"][0]["qty"] == 10 and env.db.execute("SELECT 1 FROM swing_done_today WHERE symbol = ?", (S,)).fetchone()
    assert main._swing_paper_exit_on_record(env.db, S) is None      # the released paper sale is never read as an exit of the real position
    assert go(env) == "none" and len(env.sent) == 2                 # no second real entry


@pytest.mark.parametrize("why", ["rejected", "no_stop", "held", "waiting", "unreadable", "error_reply"])
def test_a_refused_entry_leaves_the_paper_trade_untouched(env, why, monkeypatch):
    before = state(env)
    if why == "rejected":
        env.entry_ok = False
    elif why == "no_stop":
        env.sl_ok = False
        monkeypatch.setattr(main, "_maybe_place_real_swing_exit", lambda c, s, reason=None: (c.execute("DELETE FROM real_positions_swing"), c.commit(), env.sent.append(("X", s, reason))))
    elif why == "held":
        env.hold = [{"exchangeSegment": "nse_cm", "symbol": "TST", "series": "EQ", "quantity": 3}]     # at Kotak, unknown to the app
    elif why == "waiting":
        env.book = [{"trdSym": K, "trnsTp": "B", "prod": "CNC", "prcTp": "L", "ordSt": "open"}]
    elif why == "unreadable":
        monkeypatch.setattr(kotak_neo, "order_report", lambda order_id=None: (_ for _ in ()).throw(TimeoutError()))
    else:
        monkeypatch.setattr(kotak_neo, "holdings", lambda: {"stat": "Not_Ok", "errMsg": "server error"})
    assert go(env) == "kept"
    after = state(env)
    assert {k: v for k, v in after.items() if k != "log"} == {k: v for k, v in before.items() if k != "log"}
    assert after["log"][-1] == {"rejected": "failed", "no_stop": "confirmed", "held": "skipped_already_open", "waiting": "skipped_already_open",
                                "unreadable": "skipped_kotak_unreadable", "error_reply": "skipped_kotak_unreadable"}[why]
    assert [x[0] for x in env.sent] == {"rejected": ["B"], "no_stop": ["B", "SL", "X"]}.get(why, [])


@pytest.mark.parametrize("why", ["real_row", "resting", "queued", "traded_today", "not_allowed", "switch_off", "closed"])
def test_nothing_changes_when_something_real_is_there_or_the_strategy_is_not_allowed(env, why, monkeypatch):
    c = env.db
    if why == "real_row":
        c.execute("INSERT INTO real_positions_swing (symbol, kotak_trading_symbol, qty, entry_price, opened_at, day, stop_loss) VALUES (?, ?, 1, 90, 1, 'x', 80)", (S, K))
    elif why == "resting":
        monkeypatch.setattr(main, "_limit_entry_resting", lambda c, s: True)
    elif why == "queued":
        monkeypatch.setattr(main, "_open_trigger_symbols_queued", lambda c: {S})
    elif why == "traded_today":
        c.execute("INSERT INTO real_trades (ts, day, symbol, side, status) VALUES (?, 'x', ?, 'S', 'confirmed')", (time.time(), S))
    elif why == "switch_off":
        monkeypatch.setattr(main, "is_real_swing_trading_enabled", lambda: False)
    elif why == "closed":
        monkeypatch.setattr(main, "_nse_equity_market_open_now", lambda *a: False)
    monkeypatch.setattr(kotak_neo, "positions", lambda: pytest.fail("Kotak asked for a signal that fails an earlier gate"))
    before = state(env)
    assert go(env, ("other", sig()) if why == "not_allowed" else ("good_a", sig())) == "none" and state(env) == before and env.sent == []


def test_done_today_on_paper_only_does_not_block(env):
    env.db.execute("DELETE FROM signal_state_swing")
    env.db.execute("INSERT INTO swing_done_today (day, symbol) VALUES ('2026-12-24', ?)", (S,))
    env.db.commit()
    assert go(env) == "released" and state(env)["paper"][0]["strategy"] == "good_a"


def test_limit_entry_keeps_the_holder_until_it_fills(env, monkeypatch):
    rests = {"on": False}
    monkeypatch.setattr(main, "_limit_entry_resting", lambda c, s: rests["on"])
    monkeypatch.setattr(main, "_maybe_place_real_swing_entry", lambda *a, **k: rests.update(on=True))
    assert go(env) == "resting"
    s = state(env)
    assert [p["strategy"] for p in s["paper"]] == ["old_paper"] and s["open"][0]["state"] == "limit" and len(s["trades"]) == 1
    assert H.resolve(main, env.db) == 0
    rests["on"] = False
    main._swing_long_entry_filled(env.db, S, K, {"qty": 10, "fill_price": 101.0, "order_id": "L1", "fill_price_confirmed": True}, 95.0, "good_a", "why", "", 1e6)
    s = state(env)
    assert [p["strategy"] for p in s["paper"]] == ["good_a"] and s["real"][0]["sl_order_id"] == "SL1" and s["open"] == []
    assert [t["price"] for t in s["trades"] if t["action"] == "sell"] == [101.0]


def test_limit_entry_that_never_fills_leaves_nothing_behind(env, monkeypatch):
    rests = {"on": False}
    before = state(env)
    monkeypatch.setattr(main, "_limit_entry_resting", lambda c, s: rests["on"])
    monkeypatch.setattr(main, "_maybe_place_real_swing_entry", lambda *a, **k: rests.update(on=True))
    go(env)
    rests["on"] = False
    assert H.resolve(main, env.db) == 1 and state(env) == before


@pytest.mark.parametrize("filled", [True, False])
def test_restart_in_the_middle(env, filled, monkeypatch):
    """The process dies right after the order (filled) or before it: the next pass finds the note and finishes the job."""
    before = state(env)
    H.begin(main, env.db, "swing", S)
    H._put(env.db, "signal_state_swing", dict(OLD, strategy="good_a", entry_price=100.0, initial_stop_loss=95.0, qty=10, entry_day="2026-12-24"))
    main.apply_paper_trade(env.db, S, "buy", 10, 100.0)
    if filled:
        main._swing_long_entry_filled(env.db, S, K, {"qty": 10, "fill_price": 100.0, "order_id": "E1", "fill_price_confirmed": True}, 95.0, "good_a", "why", "", 1e6)
    env.db.commit()
    H.BUSY.clear()          # a new process
    H._TLS.on = False
    assert H.resolve(main, env.db) == 0     # younger than three minutes: may still be running elsewhere
    env.db.execute(f"UPDATE {H.TABLE} SET created_ts = 1")
    assert H.resolve(main, env.db) == 1
    s = state(env)
    if filled:
        assert [p["strategy"] for p in s["paper"]] == ["good_a"] and s["real"][0]["sl_order_id"] == "SL1" and s["open"] == []
    else:
        assert s == before
    assert H.resolve(main, env.db) == 0


def test_row_lost_but_real_position_there_is_settled_not_restored(env):
    """Wiped between fill and mirror: the holder never takes the row of a stock with a real position (the 5-minute backfill gives it one)."""
    H.begin(main, env.db, "swing", S)
    env.db.execute("INSERT INTO real_positions_swing (symbol, kotak_trading_symbol, qty, entry_price, opened_at, day, stop_loss, strategy) VALUES (?, ?, 10, 100, ?, 'x', 95, 'good_a')", (S, K, time.time()))
    env.db.execute(f"UPDATE {H.TABLE} SET created_ts = 1")
    H.BUSY.clear()
    H.resolve(main, env.db)
    s = state(env)
    assert s["paper"] == [] and s["open"] == [] and s["real"][0]["strategy"] == "good_a"


def test_note_is_mirrored_and_restored_after_a_wipe():
    assert H.TABLE in main._GENERIC_MIRROR_TABLES and H.TABLE not in main._GENERIC_MIRROR_GIT_TIER


@pytest.mark.parametrize("candle_there", [True, False])
def test_daily_pass_reaches_a_held_stock(env, monkeypatch, candle_there):
    """B-2244: not while the previous session's daily candle is missing (here: 5 weekdays older)."""
    prev = main._nc_trading_day(main.ist_now().date(), -1)
    last = prev if candle_there else prev - pd.offsets.BDay(5)
    df = pd.DataFrame({"Date": pd.bdate_range(end=last, periods=300).strftime("%Y-%m-%d"), "Open": 100.0, "High": 101.0, "Low": 99.0, "Close": 100.0, "Volume": 1e6})
    monkeypatch.setattr(main, "SWING_WATCHLIST", [S])
    monkeypatch.setattr(main, "_swing_prefetch_daily", lambda syms: {s: (df, None) for s in syms})
    monkeypatch.setattr(main, "_scan_only_swing_long_cells", lambda *a, **k: [("good_a", sig())] if k.get("evaluate") else [])
    for n in ("_run_sector_rotation_entries", "_run_pattern_cell_entries", "_run_short_swing_pass", "_run_short_swing_1h_pass", "_run_long_swing_1h_pass", "_maybe_sync_real_swing_stop_loss"):
        monkeypatch.setattr(main, n, lambda *a, **k: None)
    monkeypatch.setattr(main, "gap_and_go_exit_reason", lambda *a, **k: None)
    before = state(env)
    main._run_swing_scan_pass(env.db)
    if not candle_there:
        assert state(env) == before and before["real"] == []
        return
    assert state(env)["real"][0]["strategy"] == "good_a" and state(env)["paper"][0]["strategy"] == "good_a"


def test_scan_list_is_in_the_entry_chains_order(monkeypatch):
    seen = {t: {"x": 1} for t in ("minervini_vcp", "minervini_vcp_be3r", main.SWINGMINRR_TAGS[0], "gap_and_go", main.GAP_AND_GO_XROC_LIVE_TAG, main.ISLAND_ALL_TAGS[0])}
    monkeypatch.setattr(main, "_scan_cell", lambda t, fn, **k: seen.get(t))
    got = [t for t, _s in main._scan_only_swing_long_cells(None)]
    assert got == ["gap_and_go", main.SWINGMINRR_TAGS[0], "minervini_vcp_be3r", main.ISLAND_ALL_TAGS[0]]


# ------------------------------------------------------------------ swing, hourly
def test_hourly_pass_enters_only_the_allowed_strategy_over_a_paper_holder(env, monkeypatch):
    tag = next(iter(main.MACDDIV_LONG_LIVE_CELLS))
    monkeypatch.setattr(main, "_is_strategy_viable_for_real_money", lambda t: t == tag)
    df = pd.DataFrame({"Date": pd.date_range("2026-12-01 09:15", periods=80, freq="h").strftime("%Y-%m-%d %H:%M"), "Open": 100.0, "High": 101.0, "Low": 99.0, "Close": 100.0, "Volume": 1.0})
    monkeypatch.setattr(main, "_is_strategy_paper_viable", lambda t: True)
    monkeypatch.setattr(main, "_swing_1h_long_frame", lambda f, s: df)
    monkeypatch.setattr(main, "_scan_only_1h_long_cells", lambda d, count, evaluate: [(tag, sig())] if evaluate else [])
    monkeypatch.setattr(main, "macddiv_long_cell_signal", lambda d, t: sig())     # every macddiv cell fires; only `tag` may enter
    main._run_long_swing_1h_pass(env.db, [S], 1e6, "2026-12-24", set())
    assert state(env)["real"][0]["strategy"] == tag and state(env)["paper"][0]["strategy"] == tag and not H.real_only()


def test_hourly_scan_returns_what_fired(monkeypatch):
    tags = list(main.MACDDIV_LONG_LIVE_CELLS)[:1] + list(main.BRK20_1H_LONG_CELLS)[:1]
    monkeypatch.setattr(main, "_scan_cell", lambda t, fn, **k: {"x": 1} if t in tags else None)
    monkeypatch.setattr(main, "_island_4h_completed_bars", lambda d: None)
    assert [t for t, _s in main._scan_only_1h_long_cells(None, count=True, evaluate=True)] == tags


# ------------------------------------------------------------------ intraday buy and short
def intraday_row(c, table, strategy, side):
    c.execute(f"INSERT INTO {table} (symbol, day, status, entry_price, stop_loss, initial_stop_loss, target, qty, entry_ts, strategy) VALUES (?, '2026-12-24', ?, 90, 80, 80, 200, 5, 1, ?)",
              (S, side, strategy))
    c.commit()


@pytest.mark.parametrize("engine,own,other,cell", [("buy", "signal_state", "signal_state_short", "CHAN_LONG_CELLS"), ("short", "signal_state_short", "signal_state", "CHAN_SHORT_CELLS")])
@pytest.mark.parametrize("ok", [True, False])
def test_intraday_release(env, monkeypatch, engine, own, other, cell, ok):
    tag, side, opp = next(iter(getattr(main, cell))), {"buy": "long", "short": "short"}[engine], {"buy": "short", "short": "long"}[engine]
    monkeypatch.setattr(main, "_is_strategy_viable_for_real_money", lambda t: t == tag)
    c, real = env.db, H.ENGINES[engine]["real"]
    intraday_row(c, own, "universal_score", side)
    intraday_row(c, other, "universal_score_short", opp)
    snap = lambda: {t: [dict(r) for r in c.execute(f"SELECT * FROM {t}").fetchall()] for t in (own, other, "positions", "trades", H.TABLE)}  # noqa: E731
    before = snap()

    def core():
        assert H.real_only() and not main._is_strategy_wired("universal_score")
        with main.closing(main.get_db()) as k:
            assert not k.execute("SELECT 1 FROM signal_state").fetchone() and not k.execute("SELECT 1 FROM signal_state_short").fetchone()
            intraday_row(k, own, tag, side)
            if engine == "buy":
                main.apply_paper_trade(k, S, "buy", 10, 100.0)
                k.execute("INSERT INTO trades (ts, symbol, action, qty, price, fx_to_inr, strategy, raw_payload) VALUES (2, ?, 'buy', 10, 100, 1, ?, '{}')", (S, tag))
                k.commit()
        return {"action_taken": "entered_long" if engine == "buy" else "entered_short"}

    def order():
        if ok:
            with main.closing(main.get_db()) as k:
                k.execute(f"INSERT INTO {real} (symbol, kotak_trading_symbol, qty, entry_price, opened_at, day, strategy) VALUES (?, ?, 10, 100, ?, 'x', ?)", (S, K, time.time(), tag))
                k.commit()
    assert H.intraday(main, engine, S, core, order) == ("released" if ok else "kept")
    after = snap()
    if ok:
        assert [r["strategy"] for r in after[own]] == [tag] and after[other] == [] and after[H.TABLE] == []
        closed = [r["exit_reason"] for r in c.execute("SELECT exit_reason FROM short_trades_closed").fetchall()]
        assert closed == ["paper_hold_released"] and any("paper_hold_released" in t["raw_payload"] for t in after["trades"] if t["action"] == "sell")
    else:
        assert after == before
    assert H.intraday(main, engine, S, core, order) == "none"       # once per 5-minute bar


def test_intraday_engines_stop_after_the_real_money_cells(monkeypatch):
    src = open(main.__file__).read()
    for fn, nxt in (("def _auto_signal_core(", 'if _orb_wait is not None:  # B-1566'), ("def _short_signal_core(", "market_regime = _classify_market_regime(df, sma_fast")):
        body = src[src.index(fn):]
        assert body.index("_phold.real_only()") < body.index(nxt)


def test_one_chan_trade_a_day_counts_real_trades(env):
    assert H.done_today(main, env.db, S, False) and not H.done_today(main, env.db, S, True)
    env.db.execute("INSERT INTO real_trades (ts, day, symbol, side, status) VALUES (?, 'x', ?, 'B', 'confirmed')", (time.time(), S))
    assert H.done_today(main, env.db, S, True)


# ------------------------------------------------------------------ the last look at Kotak
@pytest.mark.parametrize("pos,hold,book,product,side,stops", [
    ([], [], [], "CNC", "B", False),
    ([{"trdSym": K, "exSeg": "nse_cm", "prod": "MIS", "flBuyQty": 5, "flSellQty": 0}], [], [], "CNC", "B", False),      # intraday shares never block delivery
    ([{"trdSym": K, "exSeg": "nse_cm", "prod": "MIS", "flBuyQty": 0, "flSellQty": 5}], [], [], "MIS", "S", True),
    ([], [{"exchangeSegment": "nse_cm", "symbol": "TST", "series": "EQ", "quantity": 1}], [], "MIS", "B", False),
    ([], [], [{"trdSym": K, "trnsTp": "S", "prod": "CNC", "prcTp": "SL", "trgPrc": 90, "ordSt": "trigger pending"}], "CNC", "B", False),
    ([], [], [{"trdSym": K, "trnsTp": "B", "prod": "CNC", "prcTp": "L", "ordSt": "cancelled"}], "CNC", "B", False),
    ([], [], [{"trdSym": K, "trnsTp": "S", "prod": "MIS", "prcTp": "L", "ordSt": "open"}], "MIS", "B", True),       # the other direction counts too
    ([{"trdSym": K, "exSeg": "nse_cm", "prod": "CNC", "flBuyQty": 0, "flSellQty": 2}], [], [], "CNC", "B", True),
])
def test_last_look(env, pos, hold, book, product, side, stops):
    env.pos, env.hold, env.book = pos, hold, book
    assert main._kotak_hold_stops_entry(env.db, S, K, product, side, "t", 100.0) is stops


def test_last_look_is_in_every_real_equity_entry():
    src = open(main.__file__).read()
    for fn in ("_maybe_place_real_entry", "_maybe_place_real_short_entry", "_maybe_place_real_swing_entry", "_maybe_place_real_swing_short_entry"):
        body = src[src.index(f"def {fn}("):]
        body = body[10:body.index("\ndef ")]
        assert body.count("_kotak_hold_stops_entry(") == 1 and body.index("_kotak_hold_stops_entry(") < min(body.index(x) for x in ("kotak_real_orders.place_real_entry(", "kotak_real_orders.place_real_short_entry(", "_place_limit_swing_entry(") if x in body)


def test_kotak_reads_are_bounded_and_the_stock_that_waited_goes_first(env, monkeypatch):
    clock = {"t": 9e5}
    monkeypatch.setattr(H.time, "time", lambda: clock["t"])
    monkeypatch.setattr(H, "MAX_ATTEMPTS", 2)
    ok = lambda s: H._within_limit(main, env.db, s, "B")  # noqa: E731
    assert [ok(s) for s in "ABCC"] == [True, True, False, False] and state(env)["log"] == ["skipped_paper_hold_read_limit"]
    clock["t"] += 900
    assert [ok(s) for s in "ABCB"] == [True, False, True, False]      # one place was kept for C


def test_reads_of_one_attempt(env, monkeypatch):
    n = []
    for f in ("positions", "holdings", "order_report"):
        monkeypatch.setattr(kotak_neo, f, lambda *a, f=f, **k: n.append(f) or {"data": []})
    assert go(env) == "released" and len(n) <= 5 and n[-3:] == ["positions", "holdings", "order_report"]


def test_two_strategies_in_the_same_pass_place_one_order(env, monkeypatch):
    """Daily strategy first, an hourly one on the same stock later in the pass, and the tick's retry beside it."""
    assert go(env, ("good_a", sig()), ("good_b", sig())) == "released"
    monkeypatch.setattr(main, "_is_strategy_paper_viable", lambda t: True)
    assert H.hourly_begin(main, env.db, S, [("good_b", sig())]) is None
    main._retry_pending_real_swing_orders(env.db)
    assert [x[0] for x in env.sent].count("B") == 1


def test_gates_and_limits_are_the_same_numbers():
    assert (main.SECTOR_EXPOSURE_CAP_PCT, main.CAPITAL_TRANCHES, main.REAL_TRANCHE_EXITS_ENABLED) == (50.0, 2, False)


def test_oneil_trigger_cells_are_asked_when_nothing_else_fired(env, monkeypatch):
    tag = next(t for t, c in main.B2063_CELLS.items() if c["part"] == "A")
    monkeypatch.setattr(main, "_is_strategy_viable_for_real_money", lambda t: t == tag)
    monkeypatch.setattr(main, "b2063_daily_entry_signal", lambda df, t, *a: dict(sig(), signal_day="2026-12-23"))
    assert H.swing_daily(main, env.db, S, None, [("other", sig())], 1e6, "2026-12-24") == "released" and state(env)["real"][0]["strategy"] == tag


def test_an_empty_account_is_not_an_unreadable_one(env, monkeypatch):
    monkeypatch.setattr(kotak_neo, "positions", lambda: {"stCode": 5203, "errMsg": "No Data", "stat": "Not_Ok"})
    monkeypatch.setattr(kotak_neo, "holdings", lambda: {"message": "No holdings found"})
    assert main._kotak_hold_stops_entry(env.db, S, K, "CNC", "B", "t", 100.0) is False
    monkeypatch.setattr(kotak_neo, "positions", lambda: {"error": [{"code": "10020", "message": "Session expired"}]})
    assert main._kotak_hold_stops_entry(env.db, S, K, "CNC", "B", "t", 100.0) is True
