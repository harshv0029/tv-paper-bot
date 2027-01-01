"""B-2329 (CUPID 1-Jan-2027): a market close Kotak refuses as outside the day's range is sent again at once as a limit at the
circuit, stays in the queue, is never doubled, and is replaced when the exchange moves the circuit."""
import types

import pytest

import kotak_real_orders as K

SYM = "CUPID-EQ"
REFUSED = ("RMS:Rule: Check circuit limit including square off order exceeds : Circuit breach, Order Price :220.13,  "
           "Low Price Range:178.34 High Price Range:217.96  for entity account")


class Broker:
    def __init__(self, market="rejected", limit="open", why=REFUSED):
        self.market, self.limit, self.why, self.rows, self.sent, self.cancelled = market, limit, why, [], [], []

    def place_order(self, **k):
        self.sent.append(k)
        st = self.market if k["order_type"] == "MKT" else self.limit
        oid = str(len(self.sent))
        self.rows.append({"trdSym": k["trading_symbol"], "trnsTp": k["transaction_type"], "prcTp": k["order_type"], "prc": k["price"],
                          "qty": k["quantity"], "prod": k["product"], "fldQty": k["quantity"] if st == "complete" else "0", "ordSt": st,
                          "avgPrc": "213.30" if st == "complete" else "0.00", "rejRsn": self.why if st == "rejected" else "--", "nOrdNo": oid})
        return {"nOrdNo": oid}

    def order_report(self, **_):
        return {"data": [dict(r) for r in self.rows]}


@pytest.fixture
def broker(monkeypatch):
    def make(ltp=217.96, **k):
        b = Broker(**k)
        b.ltp = ltp
        monkeypatch.setattr(K, "kotak_neo", types.SimpleNamespace(login=lambda: b, shared_login=lambda: b))
        monkeypatch.setattr(K, "_kotak_read", lambda m, **kw: b.order_report())
        monkeypatch.setattr(K, "_tick_size_for", lambda s: 0.01)
        monkeypatch.setattr(K, "_fresh_ltp", lambda s: b.ltp)
        monkeypatch.setattr(K, "CIRCUIT_CLOSE_CONFIRM_SLEEP_S", 0)
        monkeypatch.setattr(K, "_CIRCUIT_CLOSES", {})
        monkeypatch.setattr(K, "_EXIT_IN_FLIGHT", {})

        def cancel(oid):
            b.cancelled.append(oid)
            next(r for r in b.rows if r["nOrdNo"] == oid)["ordSt"] = "cancelled"
            return {"ok": True}
        monkeypatch.setattr(K, "cancel_real_order", cancel)
        return b
    return make


CASES = [(K.place_real_short_cover, K.cancel_all_open_buys, "B", "MIS", 217.96, 219.0),     # short
         (K.place_real_exit, K.cancel_all_open_sells, "S", "MIS", 178.34, 177.0),           # buy
         (K.place_real_exit, K.cancel_all_open_sells, "S", "CNC", 178.34, 177.0)]           # swing


@pytest.mark.parametrize("close,cancel,side,product,circuit,past", CASES)
def test_refused_close_waits_at_the_circuit_and_keeps_its_place(broker, close, cancel, side, product, circuit, past):
    b = broker(ltp=circuit)
    res = close(SYM, 4, product=product)
    assert [(o["order_type"], o["transaction_type"], o["product"], o["quantity"]) for o in b.sent] == [("MKT", side, product, "4"), ("L", side, product, "4")]
    assert float(b.sent[1]["price"]) == circuit
    assert res["ok"] is False and res["waiting_at_circuit"] == circuit  # not filled: the caller must keep its row
    # the next pass: nothing cancelled, nothing sent, the caller defers
    again = cancel(SYM, exit_qty=4, product=product)
    assert again["ok"] is False and "left in the queue" in again["detail"] and b.cancelled == []
    assert K._exit_in_flight(SYM, side) is None
    # a stop on top of it could fill twice: the waiting close counts as a close
    assert K.today_open_close_qty(b.rows, SYM, side, product) == (0, 4)
    # the exchange widened the circuit and the price went past the limit: cancel it, a new close goes out
    b.ltp = past
    assert cancel(SYM, exit_qty=4, product=product)["ok"] is True and b.cancelled == ["2"]
    assert K._CIRCUIT_CLOSES == {}


@pytest.mark.parametrize("close,side", [(K.place_real_short_cover, "B"), (K.place_real_exit, "S")])
def test_filled_at_once_is_a_confirmed_close(broker, close, side):
    b = broker(ltp=216.5, limit="complete")  # not at the circuit, only closer than 1% to it
    res = close(SYM, 4, product="MIS")
    assert res["ok"] and res["fill_price"] == 213.30 and res["fill_price_confirmed"] and int(res["qty"]) == 4
    assert K._CIRCUIT_CLOSES == {} and len(b.sent) == 2


def test_other_refusals_and_normal_closes_are_untouched(broker):
    b = broker(why="RMS:Margin Exceeds, insufficient fund")
    res = K.place_real_short_cover(SYM, 4)
    assert res["ok"] is False and res["rejection_kind"] == "margin" and len(b.sent) == 1
    b = broker(market="complete")
    assert K.place_real_short_cover(SYM, 4)["ok"] and len(b.sent) == 1
    assert K.cancel_all_open_buys(SYM, exit_qty=4, product="MIS")["ok"] is True


def test_limit_refused_too_is_reported_and_tried_again(broker):
    b = broker(limit="rejected")
    res = K.place_real_short_cover(SYM, 4)
    assert res["ok"] is False and "also failed" in res["detail"] and K._CIRCUIT_CLOSES == {}
    assert K.cancel_all_open_buys(SYM, exit_qty=4, product="MIS")["ok"] is True  # nothing waits: the next pass may send
    assert len(b.sent) == 2


def test_waiting_close_filled_or_cancelled_at_kotak_ends_the_wait(broker):
    for st in ("complete", "cancelled"):
        b = broker()
        K.place_real_short_cover(SYM, 4)
        b.rows[1]["ordSt"] = st
        assert K.cancel_all_open_buys(SYM, exit_qty=4, product="MIS")["ok"] is True and b.cancelled == []


def test_no_live_price_or_an_unreadable_book(broker, monkeypatch):
    b = broker()
    K.place_real_short_cover(SYM, 4)
    b.ltp = None
    assert K.cancel_all_open_buys(SYM, exit_qty=4, product="MIS")["ok"] is False  # still fresh: kept
    good = K._kotak_read
    monkeypatch.setattr(K, "_kotak_read", lambda *a, **k: {"stat": "error"})
    assert K.cancel_all_open_buys(SYM, exit_qty=4, product="MIS")["ok"] is False  # unknown book: nothing is sent on top
    monkeypatch.setattr(K, "_kotak_read", good)
    K._CIRCUIT_CLOSES[(SYM, "B")]["ts"] -= K.CIRCUIT_CLOSE_NO_PRICE_S + 1
    assert K.cancel_all_open_buys(SYM, exit_qty=4, product="MIS")["ok"] is True and b.cancelled == ["2"]


def test_price_is_rounded_inside_the_range(broker, monkeypatch):
    b = broker()
    monkeypatch.setattr(K, "_tick_size_for", lambda s: 0.05)
    K.place_real_short_cover(SYM, 4)
    K.place_real_exit(SYM, 4, product="MIS")
    assert [float(o["price"]) for o in b.sent if o["order_type"] == "L"] == [217.95, 178.35]


def test_the_log_says_it_waits(broker, monkeypatch):
    got = []
    monkeypatch.setattr(K, "_SEND_SINK", got.append)
    broker()
    K.place_real_short_cover(SYM, 4)
    assert [(e["event"], e["new_state"], e["order_id"]) for e in got] == [("kotak_placed", "accepted, waiting at the circuit", "2")]
