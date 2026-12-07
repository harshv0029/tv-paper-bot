"""B-1897 (user 2026-12-07 "All Except d"): real View 6 leg management - 5m close trail (a), ATR floor (b),
120 s arm (c), limit entry at mid with 10 s cancel (e), one lot (f). (d) not adopted."""
import sqlite3

import main
import kotak_real_fo_orders as krfo


def _db(bars, token="T1"):
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE fo_option_candles (instrument_token TEXT, bucket_start_ts REAL, open REAL, high REAL, "
              "low REAL, close REAL)")
    for s, h, lo, cl in bars:
        c.execute("INSERT INTO fo_option_candles VALUES (?,?,?,?,?,?)", (token, s, cl, h, lo, cl))
    return c


ROW = {"entry_price": 100.0, "opened_at": 10_000.0, "instrument_token": "T1"}


def test_constants_adopted_and_d_not():
    # held OFF until "deploy B-1897" (replay + arm-delay sweep first); off = legacy B-1799 behaviour
    assert main.FNO_V6_REAL_B1897 is False
    assert not main.FNO_V6_REAL_CLOSE_TRAIL and not main.FNO_V6_REAL_LIMIT_ENTRY and main.FNO_V6_REAL_MAX_LOTS == 0
    assert main.FNO_V6_REAL_TRAIL_ARM_S == 120
    assert main.FNO_V6_REAL_CATASTROPHE_PCT == 8.0 and main.FNO_V6_REAL_ATR_FLOOR_K == 3.0
    assert not hasattr(main, "FNO_V6_REAL_SKIP_DTE")  # (d) skip 0-1 DTE legs: not adopted


def test_no_trail_exit_before_arm_and_tick_dip_ignored():
    c = _db([])  # no completed bar yet: a tick dip has nothing to act on
    ct = main._fno_v6_close_trail(c, ROW, {"trail": 0.02}, ltp=90.0, now_ts=10_060.0)
    assert not ct["armed"] and not ct["breach"]
    assert abs(ct["level"] - 98.0) < 1e-9 and abs(ct["resting"] - 98.0 * 0.92) < 1e-6


def test_close_breach_after_arm():
    t0 = 10_000.0
    bars = [(t0, 100.6, 100.4, 100.5), (t0 + 300, 103.1, 100.5, 103.0), (t0 + 600, 103.0, 97.4, 97.5)]
    v = {"trail": 0.05}  # ATR floor here ~3.8% < the 5% variant trail
    ct = main._fno_v6_close_trail(_db(bars), ROW, v, now_ts=t0 + 900)
    assert ct["armed"] and ct["trail"] == 0.05 and abs(ct["level"] - 103.0 * 0.95) < 1e-6
    assert ct["last_close"] == 97.5 and ct["breach"]
    assert not main._fno_v6_close_trail(_db(bars[:2]), ROW, v, now_ts=t0 + 600)["breach"]


def test_atr_floor_widens_trail():
    t0 = 10_000.0
    # 5m ranges of ~10 on a 100 premium: 1-min ATR ~ 10/sqrt(5) = 4.47 -> 3x = 13.4% > the 2% variant trail
    bars = [(t0 - 300 * k, 105, 95, 100.0) for k in range(1, 6)]
    ct = main._fno_v6_close_trail(_db(bars), ROW, {"trail": 0.02}, now_ts=t0 + 30)
    assert 0.13 < ct["trail"] < 0.14


def test_feed_gap_falls_back_to_ltp_late_only():
    c = _db([])
    assert main._fno_v6_close_trail(c, ROW, {"trail": 0.02}, ltp=90.0, now_ts=10_300.0)["last_close"] is None
    late = main._fno_v6_close_trail(c, ROW, {"trail": 0.02}, ltp=90.0, now_ts=10_700.0)
    assert late["last_close"] == 90.0 and late["breach"]


def test_paper_trailing_exit_not_mirrored(monkeypatch):
    monkeypatch.setattr(main, "FNO_V6_REAL_CLOSE_TRAIL", True)
    calls, logs = [], []
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE real_fo_positions (leg_key TEXT, strategy_tag TEXT, kotak_trading_symbol TEXT, qty INT)")
    c.execute("INSERT INTO real_fo_positions VALUES ('V6:X', 'single_leg_v6:tg', 'XCE', 65)")
    monkeypatch.setattr(main, "_close_real_fo_option_leg", lambda conn, r, why: calls.append(why))
    monkeypatch.setattr(main, "_log_real_fo_attempt", lambda *a, **k: logs.append(a[3]))
    main._fno_v6_real_exit(c, {"contract": "X", "tag": "tg"}, "View 6 paper exit trailing_sl @ 82.6")
    assert calls == [] and logs == ["paper_trail_exit_not_mirrored"]
    main._fno_v6_real_exit(c, {"contract": "X", "tag": "tg"}, "View 6 paper exit max_hold @ 90")
    assert len(calls) == 1


def _limit(monkeypatch, fills):
    seq = iter(fills)
    cancels = []
    monkeypatch.setattr(krfo, "_send_fo_limit_buy", lambda *a, **k: {"ok": True, "order_id": "1", "raw_response": {}})
    monkeypatch.setattr(krfo, "_fo_order_fill", lambda oid: next(seq, None))
    import kotak_real_orders as kro
    monkeypatch.setattr(kro, "cancel_real_order", lambda oid: cancels.append(oid) or {"ok": True})
    t = [0.0]

    def sleep(s):
        t[0] += s
    return cancels, dict(sleep=sleep, clock=lambda: t[0])


def test_limit_entry_full_fill(monkeypatch):
    cancels, kw = _limit(monkeypatch, [(0, 0.0, "open"), (130, 84.1, "complete")])
    r = krfo.place_real_fo_entry_limit_mid("X", "nse_fo", 130, 84.12, wait_s=10, **kw)
    assert r["ok"] and r["filled_qty"] == 130 and r["avg_price"] == 84.1 and r["limit_price"] == 84.1
    assert cancels == []


def test_limit_entry_unfilled_cancelled(monkeypatch):
    cancels, kw = _limit(monkeypatch, [(0, 0.0, "open")] * 11 + [(0, 0.0, "cancelled")])
    r = krfo.place_real_fo_entry_limit_mid("X", "nse_fo", 65, 85.0, wait_s=10, **kw)
    assert r["ok"] is False and r["unfilled"] and cancels == ["1"]


def test_limit_entry_partial_fill_keeps_filled_qty(monkeypatch):
    cancels, kw = _limit(monkeypatch, [(65, 85.0, "open")] * 11 + [(65, 85.0, "cancelled")])
    r = krfo.place_real_fo_entry_limit_mid("X", "nse_fo", 130, 85.0, wait_s=10, **kw)
    assert r["ok"] and r["filled_qty"] == 65 and cancels == ["1"]
