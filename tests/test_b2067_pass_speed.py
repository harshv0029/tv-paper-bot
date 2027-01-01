"""B-2067: the View 6 pass gives the same rows, entries and exits with less waiting and less repeated work."""
import datetime as dt
import random
import threading
import time

import pytest

import main

IDX = main._FNO_INDEX_UNDERLYINGS
NOW = dt.datetime(2026, 12, 28, 11, 0)


def _leg(u, k, ot, px, spot):
    r = {"underlying": u, "strikePrice": k, "optionType": ot, "expiryDate": "31-Dec-2026", "lastPrice": px, "pChange": 12.0,
         "numberOfContractsTraded": 90000 - k, "openInterest": 5000, "changeinOpenInterest": None, "underlyingValue": spot,
         "source": "kotak"}
    r["contract"] = main._fno_label(r)
    return r


@pytest.fixture
def feed(monkeypatch):
    """NSE refuses, Kotak answers each chain after a short wait: the live state since 04-Dec."""
    log = {"kotak": [], "handshake": 0, "live": 0, "most": 0}
    lock = threading.Lock()

    def chain(u, exp=None):
        with lock:
            log["live"] += 1
            log["most"] = max(log["most"], log["live"])
            log["kotak"].append((u, exp))
        time.sleep(0.05)
        with lock:
            log["live"] -= 1
        if u in log.get("down", ()):
            return [], "Kotak: down"
        return [_leg(u, 1000 + 50 * i, ot, 100.0 + i, 1200.0) for i in range(6) for ot in ("CE", "PE")], None

    def opener(*a):
        with lock:
            log["handshake"] += 1
        return object(), {}
    monkeypatch.setattr(main, "_fno_kotak_chain", chain)
    monkeypatch.setattr(main, "_nse_opener", opener)
    monkeypatch.setattr(main, "_nse_get_json", lambda *a, **k: (_ for _ in ()).throw(OSError("403")))
    monkeypatch.setattr(main, "_bse_sensex_chain", lambda e=None: ([], "403"))
    monkeypatch.setattr(main, "_fno_most_active_fetch", lambda *a: {"lists": {}, "errors": {"index_calls": "403"}})
    monkeypatch.setattr(main, "_fno_index_day_changes", lambda: {u: 0.8 for u in IDX})
    monkeypatch.setattr(main, "_fno_kotak_spot", lambda u: (None, None))
    monkeypatch.setattr(main, "_fno_detail_with_kotak_breadth", lambda d, e=None: d)
    monkeypatch.setattr(main, "_fno_hist_record", lambda *a: None)
    monkeypatch.setattr(main, "_FNO_CHAIN_CACHE", {})
    monkeypatch.setattr(main, "_FNO_BY_INDEX_CACHE", {"ts": 0.0, "data": None})
    return log


def _snapshot(monkeypatch, side_by_side):
    main._FNO_CHAIN_CACHE.clear()
    main._FNO_BY_INDEX_CACHE.update(ts=0.0, data=None)
    seen = {}
    with monkeypatch.context() as m:
        m.setattr(main, "_fno_tape_record", lambda *a, **k: seen.update(chains=main._fno_tape_chains()))
        if not side_by_side:
            m.setattr(main, "_fno_chains_warm", lambda *a, **k: None)
        snap = main._fno_by_index_snapshot()
    return {k: snap[k] for k in ("groups", "sources", "index_pct", "errors", "ok")}, seen.get("chains")


@pytest.mark.parametrize("down", [(), ("BANKNIFTY",), IDX])
def test_side_by_side_chains_give_the_same_snapshot(feed, monkeypatch, down):
    feed["down"] = down
    one = _snapshot(monkeypatch, False)
    calls, feed["kotak"][:] = sorted(feed["kotak"]), []
    assert feed["most"] == 1
    assert _snapshot(monkeypatch, True) == one
    assert sorted(feed["kotak"]) == calls  # the same Kotak requests, no extra one
    assert 1 < feed["most"] <= main.FNO_CHAIN_WORKERS


def test_no_nse_session_while_kotak_answers(feed, monkeypatch):
    _snapshot(monkeypatch, True)
    assert feed["handshake"] == 0
    feed["down"] = ("NIFTY",)
    _snapshot(monkeypatch, True)
    assert feed["handshake"] == 1


def test_one_failing_chain_does_not_stop_the_round(feed, monkeypatch):
    real = main._fno_kotak_chain

    def chain(u, exp=None):
        if u == "FINNIFTY":
            raise ValueError("x")
        return real(u, exp)
    monkeypatch.setattr(main, "_fno_kotak_chain", chain)
    main._fno_chains_warm([(u, None) for u in IDX])
    assert {k[0] for k in main._FNO_CHAIN_CACHE} == set(IDX) - {"FINNIFTY"}


def test_held_contracts_are_quoted_once_each_before_the_loop(feed, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "v.db"))
    main.init_db()
    conn = main.get_db()
    held = [_leg("NIFTY", 1000, "CE", 1, 1), _leg("NIFTY", 1050, "PE", 1, 1), _leg("SENSEX", 1000, "CE", 1, 1)]
    for i, r in enumerate(held + held):
        conn.execute("INSERT INTO fno_momo_paper_trades (tag, day, status, contract, underlying, option_type, opened_ts, entry_price, "
                     "peak_price, stop_price) VALUES (?, '2026-12-28', 'open', ?, ?, 'CE', 1, 1, 1, 1)", (f"t{i}", r["contract"], r["underlying"]))
    main._fno_held_quotes_warm(conn, "2026-12-28")
    assert sorted(feed["kotak"]) == [("NIFTY", "31-Dec-2026"), ("SENSEX", "31-Dec-2026")]
    assert main._fno_contract_ltp(held[0]["contract"], "NIFTY") == 100.0
    assert len(feed["kotak"]) == 2  # read from the cache
    conn.close()


def _world(minute):
    """One minute of every index's 21 strikes: up, then down, so entries and exits both happen."""
    r, ch = random.Random(100 + minute), {}
    for u, spot, step in (("NIFTY", 24500, 50), ("BANKNIFTY", 52000, 100), ("SENSEX", 80500, 100)):
        s = spot * (1 + 0.0012 * (minute if minute <= 17 else 34 - minute))
        atm = round(s / step) * step
        ch[u] = ([_leg(u, atm + i * step, ot, round(main._bs_price(s, atm + i * step, 5 / 365, .14, ot) * (1 + r.random() / 2000), 2), s)
                  for i in range(-10, 11) for ot in ("CE", "PE")], atm)
    return ch


def _run_all_variants(monkeypatch, tmp_path, name, memo):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / name))
    main.init_db()
    conn, acts, solved, t0 = main.get_db(), [], [0], 1798435800.0
    for k in ("_FNO_ATMC_HIST", "_FNO_PX_HIST", "_FNO_PX_HIST_1H", "_FNO_IDX_HIST", "_FNO_OI_DAY_FIRST"):
        monkeypatch.setattr(main, k, {})
    monkeypatch.setattr(main, "_FNO_ATMC_CACHE", {"ts": 0.0, "chains": {}})
    monkeypatch.setattr(main._gtt, "_ST", {"day": None, "orders": {}, "done": {}, "why": {}})   # its once-a-day notes must not leak into the second run
    solve = main._fno_option_metrics_solve
    with monkeypatch.context() as m:
        m.setattr(main, "_fno_option_metrics_solve", lambda *a: solved.__setitem__(0, solved[0] + 1) or solve(*a))
        for v in main.FNO_MOMO_VARIANTS:
            if v["tag"] in main._FNO_MOMO_STATES:
                m.setitem(main._FNO_MOMO_STATES[v["tag"]], "last_scan_ts", 0.0)
        for k in range(0, 24):
            ts, now, ch = t0 + 60 * k, NOW + dt.timedelta(minutes=k), _world(k)
            m.setattr(main.time, "time", lambda ts=ts: ts)
            groups = {u: sorted(w[0], key=lambda x: -x["numberOfContractsTraded"]) for u, w in ch.items()}
            main._fno_hist_record(groups, ts)
            main._fno_atmc_note(ch, ts)
            detail = {u: {"last": w[0][0]["underlyingValue"], "open": 1.0, "advances": 40, "declines": 10} for u, w in ch.items()}
            main._fno_idx_hist_note(detail, ts)
            snap = {"ok": True, "groups": groups, "index_pct": {**{u: .8 for u in ch}, "INDIAVIX": 2.0}, "index_detail": detail}
            px = {x["contract"]: x["lastPrice"] for w in ch.values() for x in w[0]}
            with (main._fno_metrics_memo() if memo else main.contextlib.nullcontext()):
                for v in main.FNO_MOMO_VARIANTS[::4]:
                    acts += main._fno_momo_step(conn, now=now, snapshot=snap, now_ts=ts, variant=v, quote=lambda c, u: px.get(c))
    rows = [tuple(x) for x in conn.execute("SELECT * FROM fno_momo_paper_trades ORDER BY id")]
    scans = [tuple(x)[1:] for x in conn.execute("SELECT * FROM fno_momo_scan_log ORDER BY id")]
    conn.close()
    return acts, rows, scans, solved[0]


def test_shared_greeks_give_identical_entries_exits_and_prices(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "_nse_regular_trading_day", lambda *a, **k: True)
    monkeypatch.setattr(main, "_fno_v6_real_entry", lambda *a, **k: "skipped")
    monkeypatch.setattr(main, "_fno_v6_real_exit", lambda *a, **k: None)
    monkeypatch.setattr(main, "_fno_ml_on_v6_entry", lambda *a, **k: [])
    monkeypatch.setattr(main, "_fno_hist_restore", lambda *a: None)
    monkeypatch.setattr(main, "_fno_hist_save", lambda *a: None)
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda only=None: 1)
    a = _run_all_variants(monkeypatch, tmp_path, "a.db", False)
    b = _run_all_variants(monkeypatch, tmp_path, "b.db", True)
    assert a[:3] == b[:3]
    assert {x["action"] for x in a[0]} == {"entry", "exit"}
    assert b[3] * 5 < a[3]


def test_shared_greeks_are_copies_and_expire():
    row = _leg("NIFTY", 24500, "CE", 210.0, 24500.0)
    with main._fno_metrics_memo():
        first = main._fno_option_metrics(row, NOW)
        first["delta"] = 99
        assert main._fno_option_metrics(row, NOW)["delta"] != 99
        later = NOW + dt.timedelta(seconds=main.FNO_METRICS_MEMO_S + 1)
        assert main._fno_option_metrics(row, later) == main._fno_option_metrics_solve(row, later)
    assert main._FNO_METRICS_TLS.memo is None
