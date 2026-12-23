"""B-2088: a refused Kotak login does not lose a closing order, and a decided intraday exit that failed is sent again."""
import time

import pytest

import kotak_neo
import kotak_real_fo_orders
import kotak_real_orders as kro
import main


class _Client:
    def __init__(self):
        self.orders = []

    def place_order(self, **k):
        self.orders.append((k["transaction_type"], k["quantity"], k["trading_symbol"]))
        return {"nOrdNo": "9"}


@pytest.mark.parametrize("send,want", [
    (lambda: kro.place_real_short_cover("ABC-EQ", 5), ("B", "5", "ABC-EQ")),
    (lambda: kro.place_real_exit("ABC-EQ", 5, product="MIS"), ("S", "5", "ABC-EQ")),
    (lambda: kotak_real_fo_orders.place_real_fo_exit("OPT", "nse_fo", 75), ("S", "75", "OPT"))])
def test_closing_order_uses_the_shared_session_when_login_is_refused(monkeypatch, send, want):
    c = _Client()

    def refused():
        raise RuntimeError("Kotak Neo totp_login failed: too many request received")
    monkeypatch.setattr(kotak_neo, "login", refused)
    monkeypatch.setattr(kotak_neo, "shared_login", lambda: c)
    monkeypatch.setattr(kro, "_confirm_order_status", lambda o: {"status": "complete", "avg_price": 1.0, "filled_qty": 5})
    assert send()["ok"] is True and c.orders == [want]
    monkeypatch.setattr(kotak_neo, "shared_login", refused)
    r = send()
    assert r["ok"] is False and "too many request" in r["detail"]


def test_entries_never_use_the_fallback(monkeypatch):
    monkeypatch.setattr(kotak_neo, "login", lambda: (_ for _ in ()).throw(RuntimeError("no")))
    monkeypatch.setattr(kotak_neo, "shared_login", lambda: pytest.fail("an entry must not use the shared session"))
    assert kro.place_real_entry("ABC-EQ", 1, 100.0)["ok"] is False
    assert kro.place_real_short_entry("ABC-EQ", 1, 100.0)["ok"] is False


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "x.db"))
    main.init_db()
    monkeypatch.setattr(main, "_real_swing_exit_session_open", lambda *a: True)
    monkeypatch.setattr(main, "_reroute_orphan_intraday_to_swing", lambda *a: False)
    c = main.get_db()
    for t, extra in (("real_positions", ", product"), ("real_positions_short", "")):
        c.execute(f"INSERT INTO {t} (symbol, kotak_trading_symbol, qty, entry_price, opened_at, day{extra}) "
                  f"VALUES ('ABC.NS', 'ABC-EQ', 5, 100, ?, 'd'{', ' + repr('MIS') if extra else ''})", (time.time() - 3600,))
    c.commit()
    yield c
    c.close()


def _fail(c, leg, age, event="failed", detail="reason: short paper exit: exited_short_stop_hit; login failed: x"):
    c.execute("INSERT INTO real_order_events (ts, symbol, leg, event, detail) VALUES (?, 'ABC.NS', ?, 'intent', 'x')",
              (time.time() - age - 1, leg))
    c.execute("INSERT INTO real_order_events (ts, symbol, leg, event, detail) VALUES (?, 'ABC.NS', ?, ?, ?)",
              (time.time() - age, leg, event, detail))
    c.commit()


SIDES = [("short", main._maybe_sync_real_stop_loss_short, "_maybe_place_real_short_exit", "short_cover", "real_positions_short",
          "_ensure_signal_state_for_real_position_short"),
         ("long", main._maybe_sync_real_stop_loss, "_maybe_place_real_exit", "exit", "real_positions",
          "_ensure_signal_state_for_real_position")]


@pytest.mark.parametrize("side,sync,exit_name,leg,table,ensure", SIDES)
def test_failed_exit_is_sent_again_until_done(db, monkeypatch, side, sync, exit_name, leg, table, ensure):
    sent = []

    def do_exit(c, symbol, reason=None):
        sent.append(reason)
        c.execute(f"DELETE FROM {table} WHERE symbol = ?", (symbol,))
    monkeypatch.setattr(main, exit_name, do_exit)
    monkeypatch.setattr(main, ensure, lambda *a: pytest.fail("the decided exit was replaced by a new paper position"))
    _fail(db, leg, 90)
    sync(db, "ABC.NS")
    assert sent == [main.REAL_EXIT_RETRY_PREFIX + "short paper exit: exited_short_stop_hit"]


@pytest.mark.parametrize("side,sync,exit_name,leg,table,ensure", SIDES)
@pytest.mark.parametrize("case", ["fresh", "done", "older_position", "none", "still_fails"])
def test_retry_limits(db, monkeypatch, side, sync, exit_name, leg, table, ensure, case):
    sent, stop_pass = [], []
    monkeypatch.setattr(main, exit_name, lambda c, s, reason=None: sent.append(reason))

    class Stop(Exception):
        pass

    def reached(*a):
        stop_pass.append(1)
        raise Stop
    monkeypatch.setattr(main, ensure, reached)
    if case == "fresh":
        _fail(db, leg, 5)
    elif case == "done":
        _fail(db, leg, 200)
        _fail(db, leg, 100, event="confirmed")
    elif case == "older_position":
        _fail(db, leg, 7200)
    elif case == "still_fails":
        _fail(db, leg, 90, detail="reason: " + main.REAL_EXIT_RETRY_PREFIX + "x; login failed")
    with pytest.raises(Stop):
        sync(db, "ABC.NS")
    assert stop_pass == [1]  # the stop pass still runs, so a failed retry leaves the stop back in place
    assert sent == ([main.REAL_EXIT_RETRY_PREFIX + "x"] if case == "still_fails" else [])


def test_a_cnc_long_is_not_retried_here(db, monkeypatch):
    db.execute("UPDATE real_positions SET product = NULL")
    _fail(db, "exit", 90)
    monkeypatch.setattr(main, "_maybe_place_real_exit", lambda *a, **k: pytest.fail("CNC"))
    monkeypatch.setattr(main, "_ensure_signal_state_for_real_position", lambda *a: (_ for _ in ()).throw(ZeroDivisionError))
    with pytest.raises(ZeroDivisionError):
        main._maybe_sync_real_stop_loss(db, "ABC.NS")
