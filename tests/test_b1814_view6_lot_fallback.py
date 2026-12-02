"""B-1814 (user 2026-12-02): 2_SINGLE showed Profit -26.40 INR after +104% Total %: the SENSEX future lookup returned no
lot, so all 21 SENSEX trades were dropped from capital and INR profit. The option chain's Kotak lot is the fallback."""
import main


def test_chain_lot_used_when_future_lookup_fails(monkeypatch):
    monkeypatch.setattr(main, "_FNO_LOT_CACHE", {})
    rows = [("2026-12-03", 82800.0, "PE", "1", 20), ("2026-12-03", 82900.0, "CE", "2", 20)]
    lot = main._fno_lot_size_cached("SENSEX", now_ts=1.0, resolver=lambda u: (None, "no_future_rows"),
                                    chain=lambda u: (rows, None))
    assert lot == 20
    assert main._fno_min_capital_inr(132.496, lot) == 2649.92


def test_future_lot_still_wins(monkeypatch):
    monkeypatch.setattr(main, "_FNO_LOT_CACHE", {})
    lot = main._fno_lot_size_cached("BANKNIFTY", now_ts=1.0, resolver=lambda u: ({"lot_size": 30}, None),
                                    chain=lambda u: ([("x", 1, "PE", "1", 99)], None))
    assert lot == 30


def test_injected_resolver_alone_never_hits_the_real_chain(monkeypatch):
    monkeypatch.setattr(main, "_FNO_LOT_CACHE", {})
    monkeypatch.setattr(main, "_fno_kotak_contracts", lambda u: (_ for _ in ()).throw(AssertionError("called")))
    assert main._fno_lot_size_cached("SENSEX", now_ts=1.0, resolver=lambda u: (None, "x")) is None
