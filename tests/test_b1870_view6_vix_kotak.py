"""B-1870: with NSE 403 the strict gate also lost India VIX (every View 6 candidate skipped_sentiment_unknown). Kotak
quotes INDIA VIX so the strict gate has its VIX datum again."""
import kotak_neo

import main


def test_nse_403_india_vix_from_kotak(monkeypatch):
    calls = []

    def quotes(toks, quote_type="all"):
        calls.append(toks[0]["instrument_token"])
        return [{"ltp": "25669.3", "per_change": "0.08", "ohlc": {"open": "25677.65", "close": "25648.5"}}]

    monkeypatch.setattr(kotak_neo, "quotes", quotes)
    monkeypatch.setattr(main, "_FNO_KOTAK_SPOT_CACHE", {})
    monkeypatch.setattr(main, "_FNO_INDEX_DETAIL_CACHE", {"data": {}})
    monkeypatch.setattr(main, "_FNO_BY_INDEX_CACHE", {"ts": 0.0, "data": None})
    monkeypatch.setattr(main, "_fno_most_active_fetch",
                        lambda lists, n: {"lists": {}, "errors": {"index_calls": "HTTP Error 403: Forbidden"}})
    monkeypatch.setattr(main, "_fno_index_day_changes", lambda: {})
    monkeypatch.setattr(main, "_nse_opener", lambda: None)
    row = {"contract": "NIFTY 25500 PE 08-Dec-2026", "underlying": "NIFTY", "lastPrice": 93.45, "pChange": 5.47,
           "numberOfContractsTraded": 1609314, "source": "kotak"}
    monkeypatch.setattr(main, "_fno_chain_fetch", lambda u, e, o: [dict(row)] if u == "NIFTY" else [])
    snap = main._fno_by_index_snapshot()
    assert snap["ok"] is True  # Kotak chain rows count
    assert snap["index_pct"]["NIFTY"] == 0.08 and snap["index_pct"]["BANKNIFTY"] == 0.08
    assert snap["index_detail"]["NIFTY"]["open"] == 25677.65
    assert "INDIA VIX" in calls and snap["index_pct"]["INDIAVIX"] == 0.08
    assert snap["index_detail"]["INDIAVIX"]["last"] == 25669.3

