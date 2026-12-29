"""B-2247: when Kotak does not give the balance, no NEW real share entry is placed on an older balance, on any of the four entry
paths; one failed read is tried again first, and stops and exits never ask."""
import inspect
import time
from contextlib import closing
from unittest.mock import patch

import pytest

import kotak_neo
import main
from tests import test_b1430_real_qty_from_real_exposure as b1430
from tests.test_b1949_limit_entry_wait import _attempts, _kinds, env  # noqa: F401

SKIP = "skipped_kotak_balance_unread"


class Kotak:
    """limits(): fails `fails` times, then answers `net`."""
    def __init__(self):
        self.fails, self.net, self.reads = 0, 1_000_000.0, 0

    def limits(self):
        self.reads += 1
        if self.fails > 0:
            self.fails -= 1
            raise RuntimeError("timeout SECRETCODE")
        return {"Net": str(self.net)}


@pytest.fixture
def kotak(monkeypatch):
    k = Kotak()
    monkeypatch.setattr(kotak_neo, "limits", k.limits)
    monkeypatch.setattr(main, "REAL_BALANCE_REREAD_WAIT_SEC", 0)
    for key, v in {"value": 9621.06, "fetched_at": time.time() - 7200, "error": None, "raw": None}.items():
        monkeypatch.setitem(main._real_capital_cache, key, v)
    return k


def test_one_failed_read_is_tried_again(kotak):
    kotak.fails = 1
    main._refresh_real_capital_for_order()
    assert kotak.reads == 2 and main._kotak_balance_unread() is None and main._real_capital_cache["value"] == 1_000_000.0


def test_a_good_read_is_not_repeated(kotak):
    main._refresh_real_capital_for_order()
    assert kotak.reads == 1 and main._kotak_balance_unread() is None


def test_reason_names_the_age_and_never_the_raw_error(kotak):
    kotak.fails = 99
    main._refresh_real_capital_for_order()
    why = main._kotak_balance_unread()
    assert kotak.reads == 2 and "s ago" in why and "SECRETCODE" not in why
    main._real_capital_cache["fetched_at"] = 0.0
    assert "no good read" in main._kotak_balance_unread()


@pytest.fixture
def swing(env, kotak, monkeypatch):  # noqa: F811
    env.ltp["ltp"] = 100.0
    monkeypatch.setattr(main, "_real_swing_qty_by_risk", lambda *a, **k: main._refresh_real_capital_for_order() or 10)
    return env


@pytest.mark.parametrize("fn, stop, order", [("_maybe_place_real_swing_entry", 95.0, "mkt"),
                                             ("_maybe_place_real_swing_short_entry", 105.0, "mkt_short")])
def test_swing_and_swing_short(swing, kotak, fn, stop, order):
    kotak.fails = 99
    getattr(main, fn)(swing.conn, "TCS.NS", 10, 100.0, stop, "gap_and_go")
    assert _attempts(swing.conn) == [SKIP] and _kinds(swing) == []
    kotak.fails = 0  # Kotak answers again: the next try goes through
    getattr(main, fn)(swing.conn, "TCS.NS", 10, 100.0, stop, "gap_and_go")
    assert order in _kinds(swing)


@pytest.mark.parametrize("short", [True, False])
@pytest.mark.parametrize("fails", [99, 0])
def test_intraday_buy_and_short(kotak, monkeypatch, short, fails):
    monkeypatch.setattr(main, "DB_PATH", main.DB_PATH)  # _fresh_db sets it; put it back after the test
    b1430._fresh_db()
    kotak.fails, kotak.net = fails, b1430.CAPITAL
    fn, order = (("_maybe_place_real_short_entry", "place_real_short_entry") if short else
                 ("_maybe_place_real_entry", "place_real_entry"))
    with closing(main.get_db()) as conn:
        b1430._seed(conn, short=short, paper_stop=b1430.STOP if short else 348.0)
        ps = [p for p in b1430._common_patches() if getattr(p, "attribute", "") != "_refresh_real_capital_cache"]
        for p in ps:
            p.start()
        try:
            with patch(f"kotak_real_orders.{order}", return_value={"ok": False, "detail": "test stop"}) as place:
                getattr(main, fn)(conn, "DABUR.NS")
        finally:
            for p in ps:
                p.stop()
        assert place.called is (fails == 0)
        assert (SKIP in _attempts(conn, "DABUR.NS")) is (fails > 0)


def test_flag_and_open_queue():
    assert main._entry_reject_flag(SKIP) == "money"
    assert SKIP == main.REAL_BALANCE_UNREAD_STATUS and SKIP in main.OPEN_TRIGGER_RETRY_STATUSES


def test_exits_and_stops_never_ask():
    for name in ("_maybe_place_real_exit", "_maybe_place_real_short_exit", "_maybe_place_real_swing_exit",
                 "_maybe_place_real_swing_short_exit", "_place_real_stop_loss_with_retry",
                 "_place_real_stop_loss_with_retry_short", "_maybe_sync_real_swing_stop_loss"):
        assert "_kotak_balance_unread" not in inspect.getsource(getattr(main, name)), name
