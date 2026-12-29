"""B-2224 (28-Dec-2026): Kotak SDK 3.0.13 returns NSE F&O expiries ten years early (29Dec2016 for 29-Dec-2026), so every
NSE index and stock contract looked expired and no real option could be bought."""
import datetime as dt

import pandas as pd
import pytest

import kotak_neo
import main
import nse_fo_chain

TODAY = dt.date(2026, 12, 28)


class _Client:
    def __init__(self, rows):
        self.rows = rows

    def search_scrip(self, **kw):
        return self.rows if not isinstance(self.rows, list) else [dict(r) for r in self.rows]


def _use(monkeypatch, rows):
    monkeypatch.setitem(kotak_neo._search_scrip_client_cache, "value", _Client(rows))
    monkeypatch.setitem(kotak_neo._search_scrip_client_cache, "resolved_at", kotak_neo.time.time())


def _row(sym, exp, strike, ot="ce", lot=65):
    return {"pSymbolName": sym, "pExpiryDate": exp, "dStrikePrice;": strike * 100.0, "pOptionType": ot, "lLotSize": lot,
            "pSymbol": f"{sym}{exp}{strike}{ot}", "pTrdSymbol": f"{sym}{exp}{strike}{ot.upper()}"}


@pytest.mark.parametrize("raw,real", [("29Dec2016", "29Dec2026"), ("25Jan2017", "25Jan2027"), ("23Feb2017", "23Feb2027"),
                                      ("27Jun2021", "27Jun2031")])
def test_early_dates_move_ten_years(raw, real):
    assert kotak_neo._fix_nse_fo_expiry([{"pExpiryDate": raw}], TODAY) == [{"pExpiryDate": real}]


def test_right_dates_and_odd_values_stay():
    rows = [{"pExpiryDate": "29Dec2026"}, {"pExpiryDate": "27Dec2026"}, {"pExpiryDate": "x"}, {"pExpiryDate": None}, {}]
    assert kotak_neo._fix_nse_fo_expiry([dict(r) for r in rows], TODAY) == rows
    assert kotak_neo._fix_nse_fo_expiry({"error": "no"}, TODAY) == {"error": "no"}


def test_only_the_nse_fo_segment_is_touched(monkeypatch):
    _use(monkeypatch, [{"pExpiryDate": "29Dec2016"}])
    assert kotak_neo.search_scrip("nse_fo", "nifty")[0]["pExpiryDate"] == "29Dec2026"
    for seg in ("bse_fo", "mcx_fo", "nse_cm"):
        assert kotak_neo.search_scrip(seg, "x")[0]["pExpiryDate"] == "29Dec2016"


def _pick(monkeypatch, rows, underlying, **kw):
    _use(monkeypatch, rows)
    nse_fo_chain._fo_rows_cache.clear()
    monkeypatch.setattr(nse_fo_chain, "_ist_date", lambda: TODAY)
    monkeypatch.setattr(kotak_neo, "quotes", lambda *a, **k: [{"ltp": "10"}])
    return nse_fo_chain.select_nse_option_contract(underlying, 100.0, "call", min_dte=0, **kw)


def test_index_contract_is_found_again(monkeypatch):
    c, err = _pick(monkeypatch, [_row("NIFTY", "29Dec2016", 100), _row("NIFTY", "05Jan2017", 100)], "NIFTY")
    assert err is None and c["expiry"] == "2026-12-29"


def test_stock_contract_rolls_to_next_month(monkeypatch):
    ok = lambda e: not nse_fo_chain.must_force_close_before_expiry("YESBANK", e.strftime("%Y-%m-%d"), TODAY)  # noqa: E731
    c, err = _pick(monkeypatch, [_row("YESBANK", "29Dec2016", 100), _row("YESBANK", "25Jan2017", 100)], "YESBANK", expiry_ok=ok)
    assert err is None and c["expiry"] == "2027-01-25"


def test_hourly_bars_with_an_aware_date_column():
    """fetch_ohlc puts the time in a Date column with a time zone; the pass stopped on it every time (28-Dec, 27 errors)."""
    t = [d + pd.Timedelta(hours=h) for d in pd.to_datetime(["2026-12-24 09:15", "2026-12-28 09:15"]).tz_localize("Asia/Kolkata")
         for h in range(7)]
    df = pd.DataFrame({"Date": t, "High": 2.0, "Close": 1.0})
    now = dt.datetime(2026, 12, 28, 11, 20)
    out = main._idxopt_hourly(df, now)
    assert out["start"][-1] == pd.Timestamp("2026-12-28 10:15") and out["start"][-1].tzinfo is None
    assert main._idxopt_hourly(df.set_index("Date"), now)["start"] == out["start"]


def test_unscanned_rules_say_why():
    noon = dt.datetime(2026, 12, 28, 12, 0)
    why = lambda tag, eng: main._remark_not_scanned_why(tag, eng, "2026-12-28", [], noon)[0]  # noqa: E731
    assert why("order_block_delta", "swing") == "not_scanned_exit_only"
    assert why("sma_crossover__ng__short__1d__atrnone__v1", "swing_short") == "not_scanned_replay_below_floor"
