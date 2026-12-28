"""B-2068: the low-memory contract search answers exactly like Kotak's SDK, value for value and in the same order."""
import json
import random
import tracemalloc

import pytest

import kotak_neo  # noqa: F401 - installs the low-memory reader
import kotak_scrip_lowmem as lm
import nse_fo_chain as nf
from neo_api_client.services import scrip_search as sdk

COLS = ["pSymbol", "pGroup", "pExchSeg", "pInstType", "pSymbolName", "pTrdSymbol", "pOptionType", "pDesc", "dTickSize",
        "lLotSize", "lExpiryDate", "lPrecision", "dStrikePrice;", "pExpiryDate", "pISIN", "lMixed", "lGap", "allEmpty ",
        "lateText"] + [f"pFill{i}" for i in range(20)]


def _csv(n=9000, quoted=False, bool_col=False, broken_quote=False):
    r, names = random.Random(3), ["NIFTY", "NIFTYNXT50", "BANKNIFTY", "M&M", "BAJAJ-AUTO", "ABB ", "ABBOTINDIA", "GOLD", "GOLDM"]
    out = [",".join(COLS)]
    for i in range(n):
        nm = names[i % len(names)]
        ot = ("CE", "PE", "XX")[i % 3]
        row = {"pSymbol": 1000 + i, "pGroup": "EQ" if i % 2 else "", "pExchSeg": "nse_fo", "pInstType": "OPTSTK", "pSymbolName": nm,
               "pTrdSymbol": f"{nm.strip()}27JAN{i}{ot}", "pOptionType": ot, "pDesc": f'"{nm}, Ltd"' if quoted else f"{nm} Ltd",
               "dTickSize": 5.0 if i != n - 2 else 1.5, "lLotSize": 75, "lExpiryDate": 1798500000 + 86400 * (i % 5), "lPrecision": 2,
               "dStrikePrice;": r.choice([-1.0, 5000.0, 7500.0, 10000.5]), "pExpiryDate": 1798500000 + 86400 * (i % 5),
               "pISIN": "" if i < n / 2 else f"INE{i}", "lMixed": 7 if i != n - 1 else "NA", "lGap": 1 if i % 4001 else "",
               "lateText": "" if i < n - 5 else "0012"}
        if bool_col:
            row["pFill0"] = "True"
        if broken_quote and i == 5:
            row["pDesc"] = '"two\nlines"'
        out.append(",".join(str(row.get(c, "x" if c.startswith("pFill") else "")) for c in COLS))
    return ("\n".join(out) + "\n").encode()


@pytest.fixture
def search(monkeypatch):
    box = {"csv": _csv()}
    monkeypatch.setattr(sdk.scrip_cache, "read_csv", lambda seg: box["csv"])
    monkeypatch.setattr(lm, "_dtypes", {})
    api = sdk.ScripSearch(type("C", (), {"rest_client": None, "configuration": type("K", (), {"consumer_key": "x"})})())

    def run(symbol, seg="nse_fo", ot=None, expiry=None, strike=None, small=True):
        monkeypatch.setattr(lm, "ENABLED", small)
        return api.scrip_search(symbol, seg, expiry, ot, strike, None)
    run.box = box
    return run


def _same(a, b):
    assert json.dumps(a) == json.dumps(b)  # values, their types (5 against 5.0), column and row order


@pytest.mark.parametrize("seg", ["nse_fo", "bse_fo", "mcx_fo", "nse_cm"])
@pytest.mark.parametrize("symbol", ["nifty", "m&m", "bajaj-auto", "abb", "gold", "niftynxt50", "not there", "ltd"])
def test_same_answer_as_the_sdk(search, seg, symbol):
    for ot in (None, "CE", "ce,pe", "FUT"):
        lm.STATS.update(small=0, full=0)
        got = search(symbol, seg, ot)
        assert lm.STATS["small"] == 1 and lm.STATS["full"] == 0
        _same(got, search(symbol, seg, ot, small=False))


def test_same_with_expiry_and_strike(search):
    for kw in ({"expiry": "29DEC2026"}, {"strike": "50-75"}, {"expiry": "28DEC2026-30DEC2026", "strike": ">50"}):
        _same(search("nifty", ot="CE", **kw), search("nifty", ot="CE", small=False, **kw))


@pytest.mark.parametrize("kw,small", [({"quoted": True}, 1), ({"bool_col": True}, 0), ({"broken_quote": True}, 0)])
def test_unusual_files_give_the_same_answer(search, kw, small):
    search.box["csv"] = _csv(**kw)
    lm.STATS.update(small=0, full=0)
    got = search("gold", ot="CE")
    assert lm.STATS["small"] == small
    _same(got, search("gold", ot="CE", small=False))


def test_special_characters_and_whole_segment_use_the_full_read(search):
    for symbol in ("", "nif.y", "(gold"):
        lm.STATS.update(small=0, full=0)
        if symbol == "(gold":  # not a valid pattern: the SDK raises, and still does
            for small in (True, False):
                with pytest.raises(Exception):
                    search(symbol, small=small)
            continue
        got = search(symbol)
        assert lm.STATS["small"] == 0
        _same(got, search(symbol, small=False))


def test_only_columns_keeps_rows_and_order(search):
    want = ("pSymbol", "pSymbolName", "lExpiryDate")
    with lm.only_columns(*want):
        got = search("", "mcx_fo")
    full = search("", "mcx_fo", small=False)
    _same([[r[k] for k in want] for r in got], [[r[k] for k in want] for r in full])
    assert set(got[0]) == set(want) | {"pExpiryDate", "pOptionType", "dStrikePrice;"}
    assert getattr(lm._ctx, "columns", None) is None


def test_new_file_is_scanned_again(search):
    search("gold"), search("nifty")
    before = lm.STATS["scans"]
    search("gold")
    assert lm.STATS["scans"] == before
    search.box["csv"] = _csv(n=8000)
    search("gold")
    assert lm.STATS["scans"] == before + 1


def test_an_error_falls_back_to_the_sdk(search, monkeypatch):
    monkeypatch.setattr(lm, "_matching_lines", lambda *a: 1 / 0)
    _same(search("gold"), search("gold", small=False))
    assert "ZeroDivisionError" in lm.STATS["last_error"]


def test_memory_of_one_search(search):
    search.box["csv"] = _csv(n=40000)
    search("abb", ot="CE")  # the once-per-file type scan
    peak = {}
    for small in (True, False):
        tracemalloc.start()
        search("m&m", ot="CE", small=small)
        peak[small] = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    assert peak[True] < peak[False] / 2  # pandas 2: under a third; pandas 3 stores text smaller, so its full read is smaller too


def test_day_cache_keeps_only_the_columns_that_are_read(monkeypatch):
    row = dict.fromkeys([f"c{i}" for i in range(60)], "x") | {"pSymbolName": "ABB", "pTrdSymbol": "ABB27JAN100CE", "pSymbol": 7,
          "pOptionType": "ce", "pExpiryDate": "28Jan2027", "dStrikePrice;": 10000.0, "lLotSize": 125, "dTickSize": 5.0, "lPrecision": 2,
          "pInstType": "OPTSTK", "lExpiryDate": 1}
    monkeypatch.setattr(nf.kotak_neo, "search_scrip", lambda **kw: [row])
    monkeypatch.setattr(nf, "_fo_rows_cache", {})
    rows, err = nf._fo_rows("ABB", "CE")
    assert err is None and rows == [{k: row[k] for k in nf._FO_ROW_KEYS if k in row}]


def test_no_reader_of_fo_rows_uses_another_column():
    import re
    from pathlib import Path
    src = Path(nf.__file__).read_text()
    used = set(re.findall(r'(?:\[|\.get\()"([pdli][A-Z][A-Za-z]+;?)"', src))
    assert used <= set(nf._FO_ROW_KEYS), used - set(nf._FO_ROW_KEYS)
