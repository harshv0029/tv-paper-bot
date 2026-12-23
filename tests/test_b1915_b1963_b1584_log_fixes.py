"""B-1915: a View 6 trigger dropped by the switch or by an error leaves a row. B-1963: a day-open capital save that failed is
repeated. B-1584: the strategy of an untracked holding is read from the order log when its real_trades row is lost."""
from contextlib import closing
from unittest.mock import MagicMock

import pytest
import requests

import main

CAND = {"contract": "NIFTY 25000 CE 24-Dec-2026", "underlying": "NIFTY"}


@pytest.fixture
def c(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "l.db"))
    main.init_db()
    main._real_fo_skip_last.clear()
    with closing(main.get_db()) as conn:
        yield conn


def _rows(c):
    return [tuple(r) for r in c.execute("SELECT status, leg_key FROM real_fo_trades").fetchall()]


def test_switch_off_and_error_are_logged(c, monkeypatch):
    leg = main.FNO_V6_REAL_LEG_PREFIX + CAND["contract"]
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: False)
    assert main._fno_v6_real_entry(c, "t", {}, CAND) == "real_fo_off"
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "_fno_v6_parked", MagicMock(side_effect=RuntimeError("boom")))
    assert main._fno_v6_real_entry(c, "t", {}, CAND) == "error"
    assert _rows(c) == [("skipped_real_fo_off", leg), ("error", leg)]


def test_failed_save_of_the_raised_base_is_repeated(c, monkeypatch):
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "https://x.invalid")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "t")
    monkeypatch.setattr(main, "_day_open_capital_cache",
                        {"day": main.ist_now().strftime("%Y-%m-%d"), "value": 30163.38, "saved": None})
    monkeypatch.setattr(main, "get_scheduler_capital_inr", lambda: 30375.15)
    clock = [1000.0]
    monkeypatch.setattr(main.time, "time", lambda: clock[0])
    bad = MagicMock()
    bad.raise_for_status.side_effect = requests.HTTPError("403")
    sent = []
    answers = [bad, MagicMock()]
    monkeypatch.setattr(main.requests, "post", lambda *a, **k: sent.append(k["data"]) or answers[min(len(sent), 2) - 1])
    main._day_open_capital_inr(c), main._day_open_capital_inr(c)
    assert len(sent) == 1  # refused; not hammered
    clock[0] += 61
    main._day_open_capital_inr(c), main._day_open_capital_inr(c)
    assert len(sent) == 2 and b"30375.15" in sent[1]  # repeated once, then known as saved
    clock[0] += 600
    main._day_open_capital_inr(c)
    assert len(sent) == 2


def test_strategy_from_the_order_log(c):
    ins = "INSERT INTO real_order_events (ts, symbol, kotak_trading_symbol, leg, event, detail) VALUES (?,?,?,?,?,?)"
    for ts, leg, ev, tag in ((1, "entry", "confirmed", "old__v1"), (2, "entry", "confirmed", "new__v1"), (3, "entry", "failed", "x__v1"),
                             (4, "short_entry", "confirmed", "s__v1")):
        c.execute(ins, (ts, "ABC.NS", "ABC-EQ", leg, ev, f"reason: paper long entry signal from strategy {tag} passed the PFnet gate"))
    c.commit()
    f = main._recover_strategy_for_untracked_position
    assert (f(c, "ABC-EQ", "B"), f(c, "ABC-EQ", "S"), f(c, "NONE-EQ", "B")) == ("new__v1", "s__v1", None)


def test_open_queue_summary_falls_back_to_the_order_log(c):
    ins = "INSERT INTO real_order_events (ts, symbol, leg, event, detail) VALUES (?,?,'entry',?,?)"
    t0 = 1797911100.0  # 22-Dec-2026 09:15 IST
    txt = "reason: queued trigger failed fresh re-validation at the open: {0} | swing tag_{1}__v1: {0}: more"
    for sym, ev, why in (("A.NS", "dropped", "skipped_low_balance"), ("A.NS", "dropped", "skipped_low_balance"),
                         ("B.NS", "dropped", "skipped_already_open"), ("C.NS", "placed", "confirmed")):
        c.execute(ins, (t0, sym, "queued_trigger_" + ev, txt.format(why, sym[0])))
    c.commit()
    s = main._queued_at_open_summary(c, "2026-12-22")
    assert (s["dropped"], s["placed"], s["by_engine"]) == (2, 1, {"swing": {"dropped": 2, "placed": 1}})  # copies count once
    assert s["drop_reasons"] == {"skipped_low_balance": 1, "skipped_already_open": 1}
    assert main._queued_at_open_summary(c, "2026-12-23")["dropped"] == 0
