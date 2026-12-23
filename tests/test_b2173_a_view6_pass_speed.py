"""B-2067 / B-2057: the View 6 pass does the same work with the same results, without the repeated cost."""
import datetime as dt
import random

import main


def test_implied_vol_is_bit_identical_to_the_plain_bisection():
    r = random.Random(11)
    n = 0
    for _ in range(15_000):
        S = r.choice([100, 2500, 24500, 80500]) * r.uniform(.9, 1.1)
        K = S * r.choice([1, r.uniform(.97, 1.03), r.uniform(.7, 1.4)])
        T = r.choice([1800 / 31536000, r.uniform(.0001, .003), r.uniform(.003, 1)])
        ot = r.choice(["CE", "PE"])
        px = r.choice([round(main._bs_price(S, K, T, r.uniform(.03, 1.2), ot), 2), round(r.uniform(.05, 400), 2)])
        a, b = main._bs_implied_vol(px, S, K, T, ot), main._bs_implied_vol_plain(px, S, K, T, ot)
        assert a == b, (px, S, K, T, ot)
        n += a is not None
    assert n > 5000
    for bad in ((0, 100, 100, .1, "CE"), (5, 0, 100, .1, "CE"), (5, 100, 100, 0, "PE"), (5, 100, 100, .1, "")):
        assert main._bs_implied_vol(*bad) == main._bs_implied_vol_plain(*bad)


def test_implied_vol_needs_far_fewer_price_evaluations(monkeypatch):
    calls = [0]
    real = main.math.erf if hasattr(main, "math") else __import__("math").erf
    import math

    def erf(x):
        calls[0] += 1
        return real(x)
    monkeypatch.setattr(math, "erf", erf)
    main._bs_implied_vol(210.0, 24500, 24500, 3 / 365, "CE")
    fast, calls[0] = calls[0], 0
    main._bs_implied_vol_plain(210.0, 24500, 24500, 3 / 365, "CE")
    assert fast * 3 < calls[0]


def _db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "v6.db"))
    main.init_db()
    return main.get_db()


def test_scan_log_retention_and_open_row_lookup_use_an_index(monkeypatch, tmp_path):
    conn = _db(monkeypatch, tmp_path)
    plan = " ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN DELETE FROM fno_momo_scan_log WHERE day < '2026-01-01'"))
    assert "idx_fno_momo_scan_log_day" in plan
    plan = " ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN SELECT * FROM fno_momo_paper_trades WHERE "
                                               "status = 'open' AND tag = 'x' ORDER BY id DESC LIMIT 1"))
    assert "idx_fno_momo_paper_tag" in plan
    conn.close()


def test_pass_pushes_each_paper_table_once(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda only=None: sent.append(tuple(only)) or 1)
    with main._fno_paper_push_batch():
        for _ in range(20):
            main._fno_paper_push("fno_momo_paper_trades")
        main._fno_paper_push("fno_ml_paper_trades")
        assert sent == []
    assert sent == [("fno_momo_paper_trades", "fno_ml_paper_trades")]
    main._fno_paper_push("fno_momo_paper_trades")  # outside a pass: at once, as before
    assert len(sent) == 2


def test_pass_push_is_not_lost_on_error_and_not_delayed_past_the_cap(monkeypatch):
    sent, t = [], [0.0]
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda only=None: sent.append(tuple(only)) or 1)
    monkeypatch.setattr(main.time, "monotonic", lambda: t[0])
    try:
        with main._fno_paper_push_batch():
            main._fno_paper_push("a")
            t[0] = main.FNO_PUSH_BATCH_MAX_S + 1
            main._fno_paper_push("a")
            assert sent == [("a",)]
            main._fno_paper_push("a")
            raise RuntimeError("x")
    except RuntimeError:
        pass
    assert sent == [("a",), ("a",)] and main._FNO_PUSH_TLS.pending is None


def test_paper_row_behind_a_real_leg_is_pushed_at_once(monkeypatch, tmp_path):
    conn = _db(monkeypatch, tmp_path)
    v = next(x for x in main.FNO_MOMO_VARIANTS if x["gate"] == "basic")
    row = {"contract": "NIFTY 24500 CE 31-Dec-2026", "lastPrice": 100.0, "pChange": 12.0, "optionType": "CE",
           "strikePrice": 24500, "underlyingValue": 24500, "expiryDate": "31-Dec-2026", "numberOfContractsTraded": 9999}
    snap = {"ok": True, "groups": {"NIFTY": [row]}, "index_pct": {"NIFTY": 0.8, "INDIAVIX": 12.0}, "index_detail": {}}
    monkeypatch.setattr(main, "_nse_regular_trading_day", lambda *a, **k: True)
    monkeypatch.setattr(main, "_fno_atm10_groups", lambda *a, **k: {"NIFTY": [row]})
    monkeypatch.setattr(main, "_fno_ml_on_v6_entry", lambda *a, **k: [])
    sent = []
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda only=None: sent.append(tuple(only)) or 1)
    for real, want in (("skipped_option_not_viable", 0), ("placed", 1)):
        conn.execute("DELETE FROM fno_momo_paper_trades")
        monkeypatch.setitem(main._FNO_MOMO_STATES[v["tag"]], "last_scan_ts", 0.0)
        monkeypatch.setattr(main, "_fno_v6_real_entry", lambda *a, **k: real)
        sent.clear()
        with main._fno_paper_push_batch():
            acts = main._fno_momo_step(conn, now=dt.datetime(2026, 12, 22, 11, 0), snapshot=snap, now_ts=1.8e9, variant=v)
            assert [a["action"] for a in acts] == ["entry"]
            assert len(sent) == want
        assert len(sent) == 1
    conn.close()
