"""B-1990 / B-1991 / B-1992 / B-2000 / B-2001 (2026-12-14 code review fixes). No network, no Kotak, no Upstash."""
import datetime as dt
import inspect
import os
import tempfile
import time
from contextlib import closing
from unittest.mock import MagicMock, patch

import pytest

import instance_lease as L
import main
import nse_fo_chain


def _fresh_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    main.DB_PATH = path
    main.init_db()
    return path


# ---- B-1990: /real-order-log is bounded ----

def _seed_events(n, age_s=0.0):
    with closing(main.get_db()) as conn:
        now = time.time() - age_s
        conn.executemany(
            "INSERT INTO real_order_events (ts, symbol, kotak_trading_symbol, leg, event, order_id, prev_state, "
            "new_state, detail) VALUES (?, 'ABC.NS', 'ABC-EQ', 'sl', 'placed', ?, 'none', 'resting', 'reason: x')",
            [(now - i, str(i)) for i in range(n)])
        conn.commit()


def test_real_order_log_days_clamped_and_columns_kept():
    _fresh_db()
    _seed_events(3)
    _seed_events(2, age_s=40 * 86400)  # older than the 31-day clamp
    out = main.get_real_order_log(days=400)
    assert out["days"] == 31 and out["count"] == 3 and out["truncated"] is False
    assert set(out["events"][0]) == {"id", "ts", "symbol", "kotak_trading_symbol", "leg", "event", "order_id",
                                     "prev_state", "new_state", "detail"}
    assert main.get_real_order_log(days=0)["days"] == 1
    assert main.get_real_order_log(days=-5)["days"] == 1


def test_real_order_log_row_cap(monkeypatch):
    _fresh_db()
    monkeypatch.setattr(main, "_REAL_ORDER_LOG_MAX_ROWS", 4)
    _seed_events(6)
    out = main.get_real_order_log(days=1)
    assert out["count"] == 4 and out["truncated"] is True
    ts = [e["ts"] for e in out["events"]]
    assert ts == sorted(ts, reverse=True)  # newest first, as before


# ---- B-1991: no dead Upstash calls for the git-tier order log ----

def test_no_dead_real_order_events_upstash_calls():
    assert "real_order_events" in main._GENERIC_MIRROR_GIT_TIER
    assert "real_order_events" not in main._GENERIC_MIRROR_UPSTASH_TABLES
    for fn in (main._log_real_order_event, main._flush_kotak_sends_on_shutdown):
        assert 'only=("real_order_events",)' not in inspect.getsource(fn)
    src = open(main.__file__, encoding="utf-8").read()
    assert 'sync_generic_tables_external(only=("real_order_events",))' not in src


def test_log_real_order_event_wakes_git_push(monkeypatch):
    _fresh_db()
    main._git_tier_push_wake.clear()
    called = []
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda **k: called.append(k))
    with closing(main.get_db()) as conn:
        main._log_real_order_event(conn, "ABC.NS", "sl", "placed", reason="test")
    assert main._git_tier_push_wake.is_set() and called == []
    main._git_tier_push_wake.clear()


# ---- B-1992: real-position mirror checks the Upstash answer ----

def _resp(status, body):
    r = MagicMock()
    r.status_code = status
    r.json.return_value = body
    return r


@pytest.mark.parametrize("fn,table", [("_sync_real_positions_external", "real_positions"),
                                      ("_sync_real_positions_short_external", "real_positions_short")])
def test_real_pos_mirror_failure_is_recorded(monkeypatch, fn, table):
    _fresh_db()
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "https://x.upstash.io")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "t")
    monkeypatch.setattr(main, "_upstash_set_url", lambda k: f"https://x.upstash.io/set/{k}")
    monkeypatch.setattr(main, "_REAL_POS_MIRROR_FAIL", {"count": 0, "last_error": None, "last_key": None,
                                                        "last_at": None, "last_ok_at": None})
    noted = []
    monkeypatch.setattr(main, "_generic_mirror_note_error",
                        lambda t, op, e: noted.append((t, op, getattr(e.response, "status_code", None))))
    with closing(main.get_db()) as conn:
        with patch("main.requests.post", return_value=_resp(200, {"error": "ERR max requests limit exceeded"})):
            getattr(main, fn)(conn)
        assert main._REAL_POS_MIRROR_FAIL["count"] == 1 and "limit" in main._REAL_POS_MIRROR_FAIL["last_error"]
        with patch("main.requests.post", return_value=_resp(403, {"error": "forbidden"})):
            getattr(main, fn)(conn)
        assert main._REAL_POS_MIRROR_FAIL["count"] == 2 and noted[-1] == (table, "push", 403)
        with patch("main.requests.post", return_value=_resp(200, {"result": "OK"})) as p:
            getattr(main, fn)(conn)
            assert p.call_count == 1  # what is sent is unchanged: one SET
        assert main._REAL_POS_MIRROR_FAIL["count"] == 2 and main._REAL_POS_MIRROR_FAIL["last_ok_at"]


def test_real_pos_mirror_check_never_raises():
    assert main._real_pos_mirror_check_resp("real_positions", "k", object()) is True  # no status, no json: ok
    bad = MagicMock()
    bad.status_code = 500
    bad.json.side_effect = ValueError("not json")
    assert main._real_pos_mirror_check_resp("real_positions", "k", bad) is False


# ---- B-2000: nse_fo_chain uses the IST date ----

def test_nse_fo_chain_has_no_server_date_today():
    src = open(nse_fo_chain.__file__, encoding="utf-8").read()
    code = [ln for ln in src.splitlines() if "dt.date.today()" in ln and not ln.strip().startswith(("#", "dt.date"))]
    assert code == []


def test_ist_date_is_utc_plus_530(monkeypatch):
    class _DT(dt.datetime):
        @classmethod
        def utcnow(cls):
            return dt.datetime(2026, 12, 14, 19, 0)  # 00:30 IST on 15 Dec
    monkeypatch.setattr(nse_fo_chain.dt, "datetime", _DT)
    assert nse_fo_chain._ist_date() == dt.date(2026, 12, 15)


# ---- B-2001: young boot with an unreadable lease does not send ----

@pytest.fixture
def lease(monkeypatch):
    monkeypatch.setattr(L, "_creds", lambda: ("https://x.upstash.io", "t"))
    monkeypatch.setattr(L, "_state", {"role": "unknown", "holder": None, "checked_at": 0.0, "error": None,
                                      "claims": 0})

    def offhours(*a, **k):
        raise main.UpstashOffHoursBlocked("B-1709: Upstash not used outside market hours (off_hours)")
    monkeypatch.setattr(L.requests, "post", offhours)
    return monkeypatch


def test_young_boot_unknown_lease_blocks_sends(lease):
    lease.setattr(L, "BOOT_TS", time.time() - 10)
    reason = L.order_block_reason()
    assert reason and "young_boot_unknown_lease" in reason and L.status()["young_boot_unknown"] is True


def test_old_instance_unknown_lease_stays_fail_open(lease):
    lease.setattr(L, "BOOT_TS", time.time() - L.TTL_S - 1)
    assert L.order_block_reason() is None and L._state["role"] == "unknown"


def test_upstash_unset_stays_fail_open_even_when_young(lease):
    lease.setattr(L, "_creds", lambda: (None, None))
    lease.setattr(L, "BOOT_TS", time.time())
    assert L.order_block_reason() is None


def test_young_boot_block_goes_through_records_send(lease):
    import kotak_real_orders as kro
    lease.setattr(L, "BOOT_TS", time.time())
    sent = []

    @kro._records_send("sl", "test send")
    def fake_send(sym, qty):
        sent.append(sym)
        return {"ok": True}
    res = fake_send("ABC-EQ", 1)
    assert res["ok"] is False and res["standby_instance"] is True and sent == []
    assert "B-2001" in res["detail"]
