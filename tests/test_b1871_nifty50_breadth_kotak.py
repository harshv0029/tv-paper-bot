"""B-1871: NIFTY 50 advances/declines from Kotak quotes when NSE allIndices is unreachable."""
import main


def _reset(monkeypatch):
    monkeypatch.setattr(main, "_NIFTY50_TOKENS", {"day": None, "map": {}, "source": None, "error": None, "scrip_ts": 0.0})
    monkeypatch.setattr(main, "_NIFTY50_BREADTH_CACHE", {"ts": 0.0, "data": None})


def test_symbol_file_has_50_unique_names():
    syms = main._nifty50_symbols()
    assert len(syms) == 50 and len(set(syms)) == 50 and "RELIANCE" in syms


def test_tokens_from_feed_then_one_scrip_search(monkeypatch):
    _reset(monkeypatch)
    syms = main._nifty50_symbols()
    feed = {s + ".NS": ("nse_cm", str(1000 + i)) for i, s in enumerate(syms[:45])}
    calls = []

    def search(exchange_segment, symbol):
        calls.append((exchange_segment, symbol))
        rows = [{"pSymbolName": s, "pTrdSymbol": s + "-EQ", "pSymbol": str(2000 + i)} for i, s in enumerate(syms[45:])]
        rows.append({"pSymbolName": syms[49], "pTrdSymbol": syms[49] + "-BE", "pSymbol": "9"})  # non-EQ ignored
        return rows

    m = main._nifty50_cm_tokens(feed_map=feed, search=search)
    assert len(m) == 50 and calls == [("nse_cm", "")]
    assert m[syms[0]] == "1000" and m[syms[49]] == "2004"
    assert main._NIFTY50_TOKENS["source"] == "feed+scrip" and main._NIFTY50_TOKENS["error"] is None
    assert main._nifty50_cm_tokens(feed_map={}, search=lambda **k: 1 / 0) == m  # cached for the IST day


def test_scrip_fallback_throttled(monkeypatch):
    _reset(monkeypatch)
    main._NIFTY50_TOKENS["scrip_ts"] = main.time.time()
    m = main._nifty50_cm_tokens(feed_map={})
    assert m == {} and "deferred" in main._NIFTY50_TOKENS["error"]


def _quotes(adv, dec, unch, missing=0):
    def q(tokens, seg):
        assert seg == "nse_cm"
        out = {}
        for i, t in enumerate(tokens[:len(tokens) - missing]):
            pc = 1.2 if i < adv else -0.8 if i < adv + dec else 0.0
            out[t] = {"exchange_token": t, "per_change": str(pc)}
        return out
    return q


def test_breadth_counts_and_fills_nifty_detail(monkeypatch):
    _reset(monkeypatch)
    toks = {f"S{i}": str(i) for i in range(50)}
    monkeypatch.setattr(main, "_nifty50_cm_tokens", lambda: toks)
    b = main._nifty50_breadth_kotak(quote=_quotes(32, 15, 3))
    assert (b["advances"], b["declines"], b["unchanged"], b["quoted"]) == (32.0, 15.0, 3, 50)
    monkeypatch.setattr(main, "_nifty50_breadth_kotak", lambda: b)
    det = main._fno_detail_with_kotak_breadth({"NIFTY": {"last": 26100.0, "open": 26000.0}}, {})
    assert det["NIFTY"]["advances"] == 32.0 and det["NIFTY"]["breadth_source"] == "kotak"
    # the existing strict gate now decides instead of reading 'unknown'
    pct = {"NIFTY": 0.5, "BANKNIFTY": 0.5, "INDIAVIX": -1.0}
    det["BANKNIFTY"] = {"last": 2.0, "open": 1.0}
    assert main._fno_momo_sentiment_strict("CE", "BANKNIFTY", pct, det, breadth=True) is not None


def test_nse_breadth_stays_first(monkeypatch):
    monkeypatch.setattr(main, "_nifty50_breadth_kotak", lambda: 1 / 0)
    det = {"NIFTY": {"advances": 30.0, "declines": 20.0}}
    assert main._fno_detail_with_kotak_breadth(det, {}) is det


def test_too_few_quotes_reads_unknown(monkeypatch):
    _reset(monkeypatch)
    monkeypatch.setattr(main, "_nifty50_cm_tokens", lambda: {f"S{i}": str(i) for i in range(50)})
    assert main._nifty50_breadth_kotak(quote=_quotes(30, 10, 0, missing=15)) == {}
    errs = {}
    monkeypatch.setattr(main, "_nifty50_breadth_kotak", lambda: {})
    det = main._fno_detail_with_kotak_breadth({}, errs)
    assert "NIFTY" not in det and errs["kotak_breadth"]


def test_quote_failure_never_raises(monkeypatch):
    def boom():
        raise RuntimeError("quotes error x")
    monkeypatch.setattr(main, "_nifty50_breadth_kotak", boom)
    errs = {}
    assert main._fno_detail_with_kotak_breadth({}, errs) == {} and "quotes error" in errs["kotak_breadth"]
