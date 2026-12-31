"""B-2270 / B-2271 / B-2272: a share list that did not load is loaded again within minutes and raises a Telegram alarm, and
a queued overnight buy refused twice for the same temporary reason stays queued (live 30/31-Dec-2026)."""
import asyncio
import contextlib
import datetime as dt
import sys
import time
import types
from unittest.mock import MagicMock

import pytest

import kotak_live_feed as feed
import main

SHARES = [f"S{i}.NS" for i in range(20)]
ROWS = [{"pSymbolName": f"S{i}", "pTrdSymbol": f"S{i}-EQ", "pSymbol": str(100 + i)} for i in range(20)]


@pytest.fixture(autouse=True)
def _state(monkeypatch):
    monkeypatch.setattr(feed, "_token_map_cache", {"value": None, "resolved_at": 0.0})
    monkeypatch.setattr(feed, "_feed_status", {"connected": False, "last_error": None, "started_at_utc": None,
                                               "subscribed_symbols": [], "unresolved_symbols": [], "mcx_contracts": {}})
    monkeypatch.setattr(feed, "_live_ticks", {})
    monkeypatch.setattr(main, "_FEED_ALARM", {"active": False, "sent_ts": 0.0})
    monkeypatch.setattr(main, "_REPEAT_SKIP_LAST", {})


def test_a_failed_load_keeps_its_error():
    client = MagicMock()
    client.search_scrip.side_effect = RuntimeError("scrip file 503")
    assert feed.resolve_tokens(client, SHARES + ["^NSEI"]).keys() == {"^NSEI"}
    assert "scrip file 503" in feed._feed_status["resolve_error"]
    client.search_scrip.side_effect = None
    client.search_scrip.return_value = {"error": "x"}
    feed.resolve_tokens(client, SHARES)
    assert "dict" in feed._feed_status["resolve_error"]
    client.search_scrip.return_value = ROWS
    assert len(feed.resolve_tokens(client, SHARES)) == 20 and feed._feed_status["resolve_error"] is None


def test_an_incomplete_map_is_not_cached_and_never_replaces_a_good_one():
    full = {s: ("nse_cm", s) for s in SHARES}
    _, ok = feed._keep_token_map({"^NSEI": ("a", "b")}, SHARES)
    assert not ok and feed._token_map_cache["resolved_at"] == 0.0
    _, ok = feed._keep_token_map(full, SHARES)
    assert ok and feed._token_map_cache["resolved_at"] > 0
    m, ok = feed._keep_token_map({}, SHARES)  # the next day's load fails: yesterday's tokens stay in use
    assert ok and set(SHARES) <= set(m)


def test_few_missing_shares_are_fine_but_a_missing_commodity_is_not():
    m = {s: ("nse_cm", s) for s in SHARES[feed.MAX_MISSING_SHARES:]}
    assert feed._keep_token_map(m, SHARES)[1] is True
    feed._token_map_cache["value"] = None
    assert feed._keep_token_map(m, SHARES + ["GC=F"])[1] is False


def test_run_feed_loads_the_list_again_and_then_streams(monkeypatch):
    calls, subs, idx = [], [], []

    def resolve(_c, syms):
        calls.append(1)
        return {"^NSEI": ("nse_cm", "26000")} if len(calls) < 3 else {s: ("nse_cm", s) for s in syms}

    class WS:
        async def subscribe_scrips(self, t):
            subs.append(len(t))

        async def subscribe_index(self, t):
            idx.append(t)

        def __aiter__(self):
            return self

        async def __anext__(self):
            await asyncio.sleep(3600)

    @contextlib.asynccontextmanager
    async def fake_retiring(ws):
        yield ws

    mod = types.SimpleNamespace(WsToken=lambda *a: a, SFeedScrip=type("SFeedScrip", (), {}), SFeedIndex=type("SFeedIndex", (), {}))
    monkeypatch.setitem(sys.modules, "neo_api_client.websocket.feed", mod)
    monkeypatch.setattr(feed, "resolve_tokens", resolve)
    monkeypatch.setattr(feed, "retiring", fake_retiring)
    monkeypatch.setattr(feed.kotak_neo, "login", lambda: types.SimpleNamespace(create_websocket=WS))
    monkeypatch.setattr(feed, "RESTART_BACKOFF_MIN_SECONDS", 0.05)
    monkeypatch.setattr(main, "_heavy_startup_resolve_lock", asyncio.Lock())

    async def go():
        t = asyncio.create_task(feed.run_feed(["^NSEI"] + SHARES))
        for _ in range(200):
            await asyncio.sleep(0.02)
            if len(subs) == 3:
                break
        await asyncio.sleep(0.3)
        t.cancel()
    asyncio.run(go())
    assert subs == [0, 0, 20] and [len(t) for t in idx] == [1, 1, 1] and len(calls) == 3  # loaded again twice, then left alone
    assert feed._feed_status["unresolved_symbols"] == [] and feed._feed_status["reload_at_utc"] is None


def _alarm(monkeypatch, *hm, day=29):
    sent = []
    monkeypatch.setattr(main._tgn, "send", lambda t, *a, **k: sent.append(t))
    monkeypatch.setattr(main, "_BOOT_TS", time.time() - 3600)
    main._feed_alarm_tick(dt.datetime(2026, 12, day, *hm))
    return sent


def test_health_and_alarm_see_shares_that_never_loaded(monkeypatch):
    feed._feed_status.update(connected=True, started_at_utc=time.time() - 3600, subscribed_symbols=["^NSEI"],
                             unresolved_symbols=list(SHARES))
    r = feed.feed_check(True)
    assert r["ok"] is False and r["not_loaded"] == r["wrong_count"] == 20
    assert "20 shares" in _alarm(monkeypatch, 9, 5)[0]
    assert _alarm(monkeypatch, 9, 6) == []  # not repeated inside 30 min
    main._FEED_ALARM["sent_ts"] -= 1801
    assert len(_alarm(monkeypatch, 9, 40)) == 1
    now = time.time()
    feed._feed_status.update(subscribed_symbols=list(SHARES), unresolved_symbols=[])
    feed._live_ticks.update({s: {"ltp": 10.0, "trading_symbol": "X-EQ", "updated_at_utc": now} for s in SHARES})
    assert "back" in _alarm(monkeypatch, 9, 50)[0] and feed.feed_check(True)["ok"] is True
    assert _alarm(monkeypatch, 9, 51) == []


def test_alarm_on_a_silent_or_disconnected_feed_only_in_the_session(monkeypatch):
    feed._feed_status.update(connected=True, started_at_utc=time.time() - 3600, subscribed_symbols=list(SHARES))
    feed._live_ticks.update({s: {"ltp": 10.0, "trading_symbol": "X-EQ", "updated_at_utc": time.time() - 900}
                             for s in SHARES})
    assert "no share price" in _alarm(monkeypatch, 11, 0)[0]
    main._FEED_ALARM["active"] = False
    feed._feed_status["connected"] = False
    assert "not connected" in _alarm(monkeypatch, 11, 0)[0]
    main._FEED_ALARM["active"] = False
    assert _alarm(monkeypatch, 16, 0) == [] and _alarm(monkeypatch, 11, 0, day=27) == []  # after hours, Sunday
    monkeypatch.setattr(main._tgn, "send", lambda *a, **k: pytest.fail("sent right after a boot"))
    monkeypatch.setattr(main, "_BOOT_TS", time.time() - 60)
    main._feed_alarm_tick(dt.datetime(2026, 12, 29, 11, 0))


def _swing_row(sym):
    return {"symbol": sym, "strategy": "", "qty": 1, "entry_price": 100.0, "stop_loss": 95.0, "engine": "swing"}


@pytest.mark.parametrize("status,stays", [("skipped_no_live_tick", True), ("skipped_strategy_paused", False)])
def test_second_identical_refusal_reports_its_real_reason(monkeypatch, status, stays):
    main.init_db()
    from contextlib import closing
    with closing(main.get_db()) as conn:
        sym = "ZZ" + status[-4:].upper() + ".NS"
        conn.execute("DELETE FROM signal_state_swing WHERE symbol = ?", (sym,))
        conn.execute("DELETE FROM real_trades WHERE symbol = ?", (sym,))
        conn.execute("INSERT INTO signal_state_swing (symbol, qty, entry_price, initial_stop_loss, strategy, entry_day, entry_ts) "
                     "VALUES (?, 1, 100, 95, 'gap_and_go', '2026-12-29', 1.0)", (sym,))
        conn.commit()
        monkeypatch.setattr(main, "_maybe_place_real_swing_entry",
                            lambda c, s, q, e, sl, strat: main._log_real_attempt(c, s, "B", status, strategy=strat))
        row = _swing_row(sym)
        assert main._replay_one_swing_trigger(conn, row)[0] == status
        time.sleep(0.01)
        assert main._replay_one_swing_trigger(conn, row)[0] == status  # was skipped_real_switch_off_or_orphan
        assert conn.execute("SELECT COUNT(*) FROM real_trades WHERE symbol = ?", (sym,)).fetchone()[0] == 1
        assert (status in main.OPEN_TRIGGER_RETRY_STATUSES) is stays
        monkeypatch.setattr(main, "_maybe_place_real_swing_entry", lambda *a: None)  # truly no attempt: as before
        time.sleep(0.01)
        assert main._replay_one_swing_trigger(conn, row)[0] == "skipped_real_switch_off_or_orphan"
        conn.execute("DELETE FROM signal_state_swing WHERE symbol = ?", (sym,))
        conn.execute("DELETE FROM real_trades WHERE symbol = ?", (sym,))
        conn.commit()
