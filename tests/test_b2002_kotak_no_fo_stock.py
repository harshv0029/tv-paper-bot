"""B-2002 (IREDA 14 Dec): a name on the static stock F&O list that Kotak's nse_fo search answers "No data found" for
is remembered for the IST day, and the stock option path then logs skipped_not_fo_stock (no repeat search)."""
import nse_fo_chain as nf


def test_no_data_found_marks_underlying_for_today(monkeypatch):
    nf._KOTAK_NO_FO.clear()
    monkeypatch.setattr(nf.kotak_neo, "search_scrip", lambda **kw: {"error": [{"message": "No data found"}]})
    rows, err = nf._fo_rows("IREDA", "PE")
    assert rows == [] and "No data found" in err
    assert nf.kotak_has_no_fo("IREDA") and nf.kotak_has_no_fo("ireda")
    assert not nf.kotak_has_no_fo("IRFC")


def test_other_errors_and_success_do_not_mark(monkeypatch):
    nf._KOTAK_NO_FO.clear()
    monkeypatch.setattr(nf.kotak_neo, "search_scrip", lambda **kw: {"error": "timeout"})
    nf._fo_rows("IRFC", "CE")
    assert not nf.kotak_has_no_fo("IRFC")
    nf._KOTAK_NO_FO["IRFC"] = nf._ist_date()
    monkeypatch.setattr(nf.kotak_neo, "search_scrip", lambda **kw: [{"pSymbolName": "IRFC", "pTrdSymbol": "X"}])
    nf._fo_rows_cache.pop(("IRFC", "PE"), None)
    nf._fo_rows("IRFC", "PE")
    assert not nf.kotak_has_no_fo("IRFC")  # a real answer clears it


def test_index_names_never_marked(monkeypatch):
    nf._KOTAK_NO_FO.clear()
    monkeypatch.setattr(nf.kotak_neo, "search_scrip", lambda **kw: {"error": "No data found"})
    nf._fo_rows_cache.pop(("NIFTY", "XX"), None)
    nf._fo_rows("NIFTY", "XX")
    assert not nf.kotak_has_no_fo("NIFTY")


def test_stock_option_path_logs_skipped_not_fo_stock(monkeypatch):
    import main
    nf._KOTAK_NO_FO.clear()
    nf._KOTAK_NO_FO["IREDA"] = nf._ist_date()
    logged = []
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "_swing_option_underlying", lambda s: "IREDA")
    monkeypatch.setattr(main, "_swing_real_entry_session_open", lambda *a, **k: True)
    monkeypatch.setattr(main, "_log_real_fo_attempt", lambda conn, leg, side, status, **k: logged.append((leg, status)))
    fn = next(getattr(main, n) for n in dir(main) if n == _OPTION_FN)
    fn(None, "IREDA.NS", "x", right="put", owner="short")
    assert logged == [("IREDA:PUT", "skipped_not_fo_stock")]


_OPTION_FN = "_maybe_place_equity_option_leg"
