"""B-1835 weekly-only roll-7 twins, B-1836 ATR initial-stop roll-7 twins, B-1833 trendday family parked to paper.
All PAPER: the new variants enter real money only through the normal viability rule; parked tags never do."""
import datetime as dt
import json
import os
import tempfile
import time

import pytest

import main

W2 = "fno_mostactive_momo__fast5m_idxconfirm_delta_ivrel_alldte_weeklyonly__long_opt__5m__trail2_hold15__v1"
W5 = "fno_mostactive_momo__fast5m_idxconfirm_delta_ivrel_alldte_weeklyonly__long_opt__5m__trail5_hold15__v1"
A10 = "fno_mostactive_momo__fast5m_idxconfirm_delta_ivrel_alldte__long_opt__5m__trail2_hold15_atrstop1p0__v1"
A15 = "fno_mostactive_momo__fast5m_idxconfirm_delta_ivrel_alldte__long_opt__5m__trail2_hold15_atrstop1p5__v1"
NEW = (W2, W5, A10, A15)
V = {v["tag"]: v for v in main.FNO_MOMO_VARIANTS}


def test_new_variants_active_registered_and_rolled():
    import strategy_registry as sr
    names = {d.name for d in sr.REGISTRY} if hasattr(sr, "REGISTRY") else set()
    for t in NEW:
        assert t in V and t in main.FNO_V6_ROLLS, t
        assert not names or t in names, t
        assert V[t]["gate"] == "fast_v3" and V[t]["universe"] == "atm10_top5"
    assert V[W2]["trail"] == main.FNO_MOMO_TRAIL_PCT and V[W5]["trail"] == 0.05
    assert V[A10]["atr_stop_k"] == 1.0 and V[A15]["atr_stop_k"] == 1.5
    base = V[main.FNO_MOMO_V3B_TAG]
    assert "underlyings" not in base and "atr_stop_k" not in base  # roll 7 itself unchanged


def test_weekly_filter_only_nifty_sensex():
    f = main._fno_variant_leg_filter(V[W2], time.time(), "2026-12-02")
    assert f({"contract": "NIFTY 08-Dec-2026 26000 CE"}, "NIFTY", 100.0) is None
    assert f({"contract": "SENSEX 04-Dec-2026 85000 CE"}, "SENSEX", 100.0) is None
    for u in ("BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"):
        assert f({"contract": f"{u} 30-Dec-2026 1 CE"}, u, 100.0) == "skipped_variant_index"


def _hist(monkeypatch, now_ts, step_s=30, n_min=20, amp=10.0):
    pts = [(now_ts - n_min * 60 + i * step_s + 1, 26000.0 + (amp if i % 2 else -amp))
           for i in range(int(n_min * 60 // step_s))]
    monkeypatch.setitem(main._FNO_IDX_HIST, "NIFTY", pts)


def test_atr5m_and_stop_calc(monkeypatch):
    now_ts = 1_800_000_000.0
    _hist(monkeypatch, now_ts)
    atr = main._fno_idx_atr5m("NIFTY", now_ts)
    assert atr == pytest.approx(20.0)
    stop, d = main._fno_atr_stop_price(V[A15], "NIFTY", 100.0, -0.5, now_ts)
    assert stop == pytest.approx(100.0 - 1.5 * 20.0 * 0.5) and d["delta"] == 0.5 and d["k"] == 1.5
    stop, d = main._fno_atr_stop_price(V[A10], "NIFTY", 100.0, 0.5, now_ts)
    assert stop == pytest.approx(90.0)


def test_atr_unavailable_skips(monkeypatch):
    now_ts = 1_800_000_000.0
    monkeypatch.setitem(main._FNO_IDX_HIST, "NIFTY", [(now_ts - 60, 26000.0), (now_ts - 30, 26010.0)])
    assert main._fno_idx_atr5m("NIFTY", now_ts) is None
    assert main._fno_atr_stop_price(V[A10], "NIFTY", 100.0, 0.5, now_ts) == (None, "skipped_atr_stop_unavailable")
    _hist(monkeypatch, now_ts)
    assert main._fno_atr_stop_price(V[A10], "NIFTY", 100.0, None, now_ts) == (None, "skipped_atr_stop_unavailable")
    assert main._fno_atr_stop_price(V[A10], "NIFTY", 5.0, 0.5, now_ts) == (None, "skipped_atr_stop_out_of_range")


def test_trail_stop_keeps_atr_stop_until_breakeven():
    row = {"stop_price": 90.0, "entry_price": 100.0}
    assert main._fno_momo_trail_stop(V[A10], row, 101.0) == 90.0  # trail 98.98 < entry: ATR stop holds
    assert main._fno_momo_trail_stop(V[A10], row, 110.0) == pytest.approx(107.8)  # trail took over
    assert main._fno_momo_trail_stop(V[A10], {"stop_price": 107.8, "entry_price": 100.0}, 105.0) == 107.8  # never down
    assert main._fno_momo_trail_stop(V[main.FNO_MOMO_V3B_TAG], row, 101.0) == pytest.approx(98.98)  # unchanged


@pytest.fixture
def db(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda *a, **k: None)
    monkeypatch.setattr(main, "_nse_regular_trading_day", lambda now: True)
    monkeypatch.setattr(main, "_fno_ml_on_v6_entry", lambda *a, **k: None)
    real = []
    monkeypatch.setattr(main, "_fno_v6_real_entry", lambda conn, tag, *a, **k: real.append(tag))
    return real


def _step(monkeypatch, tag, now_ts, delta=0.5):
    cand = {"contract": "NIFTY 08-Dec-2026 26000 CE", "underlying": "NIFTY", "option_type": "CE", "lastPrice": 100.0,
            "pChange": 5.0, "rank": 1, "row": {"numberOfContractsTraded": 5000}}
    om = {"delta": delta, "oi_build": None, "iv_pct": 12.0, "theta_per_day": 1.0, "theta_frac": 0.01}
    monkeypatch.setattr(main, "_fno_momo_pick_v3", lambda *a, **k: (cand, om, [cand]))
    monkeypatch.setitem(main._FNO_MOMO_STATES, tag, {"last_scan_ts": 0.0, "last_scan": None})
    snap = {"ok": True, "groups": {"NIFTY": [dict(cand)]}, "index_pct": {"NIFTY": 0.5}, "index_detail": {}}
    now = dt.datetime(2026, 12, 2, 11, 0)
    with main.closing(main.get_db()) as c:
        main._fno_momo_step(c, now=now, snapshot=snap, now_ts=now_ts, variant=V[tag])
        return c.execute("SELECT * FROM fno_momo_paper_trades WHERE tag = ?", (tag,)).fetchall()


def test_step_atr_skip_is_logged_no_entry(monkeypatch, db):
    now_ts = 1_800_000_000.0
    monkeypatch.setitem(main._FNO_IDX_HIST, "NIFTY", [])
    assert _step(monkeypatch, A10, now_ts) == []
    assert main._FNO_MOMO_STATES[A10]["last_scan"]["skip"] == "skipped_atr_stop_unavailable"
    assert db == []


def test_step_atr_entry_uses_atr_stop(monkeypatch, db):
    now_ts = 1_800_000_000.0
    _hist(monkeypatch, now_ts)
    rows = _step(monkeypatch, A15, now_ts)
    assert len(rows) == 1 and rows[0]["stop_price"] == pytest.approx(85.0)
    assert json.loads(rows[0]["entry_meta"])["atr_stop"]["atr5m"] == pytest.approx(20.0)
    assert db == [A15]  # the real mirror is still called; it is gated by viability like any variant


def test_trendday_family_parked():
    tags = {v["tag"] for v in main.FNO_MOMO_ALL_VARIANTS if "trendday" in v["tag"]}
    cmb = {v["tag"] for v in main.FNO_MOMO_B1866_GRID + main.FNO_MOMO_B1891_GRID + main.FNO_MOMO_B1926_GRID + main.FNO_MOMO_B2052_GRID + main.FNO_MOMO_B2053_GRID + main.FNO_MOMO_B2076_GRID + main.FNO_MOMO_B2101_GRID}  # B-1866/B-1891 grids parked too
    assert tags and (tags | cmb) - set(main.FNO_V6_BACKTEST_JUDGED) == set(main.FNO_V6_PARKED_TAGS) and len(main.FNO_V6_BACKTEST_JUDGED) == 1  # B-2317
    assert all(t in V for t in tags if t in {v["tag"] for v in main.FNO_MOMO_VARIANTS})  # paper keeps running
    assert not any(main._fno_v6_parked(t) for t in NEW + (main.FNO_MOMO_V3B_TAG,))


def test_parked_never_real(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "_fno_option_viable", lambda tag: (True, "Top5"))
    buys = []
    monkeypatch.setattr(main, "_real_fo_buy_contract", lambda *a, **k: buys.append(a))
    tag = next(iter(main.FNO_V6_PARKED_TAGS))
    cand = {"contract": "NIFTY 08-Dec-2026 26000 CE", "underlying": "NIFTY", "option_type": "CE", "row": {}}
    with main.closing(main.get_db()) as c:
        st = main._fno_v6_real_entry(c, tag, V.get(tag, {}), cand, now=dt.datetime(2026, 12, 2, 11, 0))
        last = c.execute("SELECT status, detail FROM real_fo_trades ORDER BY id DESC LIMIT 1").fetchone()
    assert st == "skipped_parked" and buys == []
    assert last["status"] == "skipped_parked" and tag in last["detail"]
