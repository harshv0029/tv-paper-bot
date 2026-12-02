"""B-1838 (user 2026-12-02 'Ok'): a real View 6 single-leg entry waits 15 min after the last real entry/exit of the
same contract, across all View 6 variants. Derived from the durable tables, so it survives a restart. Paper is
never blocked (only the real mirror is gated here)."""
import datetime as dt
import os
import tempfile
import time
from contextlib import closing

import pytest

import main

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
T_OK = dt.datetime(2026, 12, 2, 11, 0, tzinfo=IST)
TAG = main.FNO_MOMO_VARIANTS[0]["tag"]
TAG2 = main.FNO_MOMO_VARIANTS[1]["tag"]
VAR = main.FNO_MOMO_VARIANTS[0]
LEG = "V6:SENSEX 03-Dec-2026 82800 PE"
KTS = "SENSEX26D0382800PE"
CAND = {"contract": "SENSEX 03-Dec-2026 82800 PE", "underlying": "SENSEX", "option_type": "PE",
        "row": {"expiryDate": "03-Dec-2026", "strikePrice": 82800.0}}
CAND_OTHER = {"contract": "SENSEX 03-Dec-2026 82900 PE", "underlying": "SENSEX", "option_type": "PE",
              "row": {"expiryDate": "03-Dec-2026", "strikePrice": 82900.0}}


def _contract(*a):
    k = float(a[3])
    return ({"underlying": "SENSEX", "right": "put", "expiry": "2026-12-03", "strike": k, "premium": 100.0,
             "kotak_trading_symbol": f"SENSEX26D03{int(k)}PE", "instrument_token": "1", "exchange_segment": "bse_fo",
             "lot_size": 20}, None)


@pytest.fixture(autouse=True)
def db(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "_fno_option_viable", lambda tag: (True, "Top5"))
    monkeypatch.setattr(main, "_fno_v6_real_contract", _contract)
    monkeypatch.setitem(main._real_capital_cache, "value", 200000.0)
    buys = []
    monkeypatch.setattr(main, "_real_fo_buy_contract", lambda *a, **k: buys.append(a[1]))
    return buys


def _exit_row(c, ts, leg_key=LEG, kts=KTS, status="confirmed", side="S"):
    c.execute("INSERT INTO real_fo_trades (ts, day, leg_key, kotak_trading_symbol, side, status, detail) "
              "VALUES (?, '2026-12-02', ?, ?, ?, ?, 'reason: View 6 paper exit trailing_sl')",
              (ts, leg_key, kts, side, status))
    c.commit()


def _last_status(c):
    return c.execute("SELECT status, detail FROM real_fo_trades ORDER BY id DESC LIMIT 1").fetchone()


def test_constant():
    assert main.FNO_V6_REENTRY_COOLDOWN_S == 900


def test_blocked_within_15_min_of_an_exit_by_another_variant(db):
    now = time.time()
    with closing(main.get_db()) as c:
        _exit_row(c, now - 60)  # 1_ variant sold it a minute ago
        assert main._fno_v6_real_entry(c, TAG2, VAR, CAND, now=T_OK, now_ts=now) == "skipped_reentry_cooldown"
        st, det = _last_status(c)
        assert st == "skipped_reentry_cooldown" and "B-1838" in det and f"tag={TAG2}" in det
    assert db == []


def test_blocked_after_a_real_entry_too(db):
    now = time.time()
    with closing(main.get_db()) as c:
        _exit_row(c, now - 120, side="B")
        assert main._fno_v6_real_entry(c, TAG, VAR, CAND, now=T_OK, now_ts=now) == "skipped_reentry_cooldown"
    assert db == []


def test_allowed_after_15_min(db):
    now = time.time()
    with closing(main.get_db()) as c:
        _exit_row(c, now - 901)
        main._fno_v6_real_entry(c, TAG, VAR, CAND, now=T_OK, now_ts=now)
    assert db == [LEG]


def test_skipped_rows_do_not_start_a_cooldown(db):
    now = time.time()
    with closing(main.get_db()) as c:
        _exit_row(c, now - 30, side="B", status="skipped_money")
        main._fno_v6_real_entry(c, TAG, VAR, CAND, now=T_OK, now_ts=now)
    assert db == [LEG]


def test_different_strike_allowed(db):
    now = time.time()
    with closing(main.get_db()) as c:
        _exit_row(c, now - 60)
        main._fno_v6_real_entry(c, TAG, VAR, CAND_OTHER, now=T_OK, now_ts=now)
    assert db == ["V6:" + CAND_OTHER["contract"]]


def test_same_kotak_symbol_under_another_leg_key_blocked(db):
    now = time.time()
    with closing(main.get_db()) as c:
        _exit_row(c, now - 60, leg_key="V6:other-spelling", kts=KTS, status="closed_per_kotak")
        assert main._fno_v6_real_entry(c, TAG, VAR, CAND, now=T_OK, now_ts=now) == "skipped_reentry_cooldown"
        assert _last_status(c)[0] == "skipped_reentry_cooldown"
    assert db == []


def test_works_from_order_log_after_a_restart(db):
    """real_fo_trades lost (B-1827 boot wipe), only the journaled order log survives; no in-memory state."""
    now = time.time()
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO real_order_events (ts, symbol, kotak_trading_symbol, leg, event, detail) "
                  "VALUES (?, ?, ?, 'fo_exit', 'confirmed', 'View 6 paper exit trailing_sl')", (now - 200, LEG, KTS))
        c.commit()
    with closing(main.get_db()) as c:  # fresh connection = simulated restart
        assert main._fno_v6_real_entry(c, TAG, VAR, CAND, now=T_OK, now_ts=now) == "skipped_reentry_cooldown"
        assert main._fno_v6_real_entry(c, TAG, VAR, CAND, now=T_OK, now_ts=now + 701) != "skipped_reentry_cooldown"
    assert db == [LEG]


def test_reason_shows_in_option_rejects(db, monkeypatch):
    monkeypatch.setattr(main, "_fno_opt_viab_eval", lambda slots, variants: {})
    monkeypatch.setattr(main, "fno_momo_paper", lambda limit=1, tag="": {"variants": {}})
    now = time.time()
    with closing(main.get_db()) as c:
        _exit_row(c, now - 60)
        main._fno_v6_real_entry(c, TAG, VAR, CAND, now=T_OK, now_ts=now)
    d = main.fno_option_rejects(view=6, mode="rolling")
    o = d["indices"]["SENSEX"]
    assert o["skip_reasons"].get("reentry_cooldown") == 1 and o["reject_flags"]["other"] == 1
