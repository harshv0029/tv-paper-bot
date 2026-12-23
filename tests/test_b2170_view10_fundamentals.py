"""B-2170 View 10: screens, weekly collector rows, the app's fetch-and-keep behaviour, page wiring, and no link to trading code."""
import datetime as dt
import json
import os
import re
import sys

import pandas as pd
import pytest

import fundamentals as F
import main

ROOT = os.path.dirname(main.__file__)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import fundamentals_collect as C  # noqa: E402

TODAY = dt.date(2026, 12, 22)
INFO = {"longName": "Test Ltd", "sector": "Energy", "industry": "Oil", "marketCap": 1e12, "currentPrice": 100.0, "trailingPE": 10.0,
        "priceToBook": 1.2, "returnOnEquity": 0.18, "debtToEquity": 40.0, "freeCashflow": 6e10, "revenueGrowth": 0.3,
        "earningsGrowth": 0.4, "profitMargins": 0.05, "dividendYield": 0.48, "financialCurrency": "INR"}


def _q(cols, sales, profit):
    return pd.DataFrame([sales, profit], index=["Total Revenue", "Net Income"], columns=[pd.Timestamp(c) for c in cols])


def test_quarter_compares_with_the_same_quarter_last_year():
    q = _q(["2026-09-30", "2026-06-30", "2025-09-30"], [120, 500, 100], [6, 90, 10])
    r = C.row("X", INFO, q, {"Earnings Date": [dt.date(2026, 10, 1), dt.date(2027, 1, 15)]}, TODAY)
    assert (r["quarter"], r["sales_yoy"], r["profit_yoy"], r["margin"], r["margin_prev"]) == ("2026-09-30", 20.0, -40.0, 5.0, 10.0)
    assert (r["roe"], r["debt_eq"], r["fcf_yield"], r["cap_cr"], r["next_results"]) == (18.0, 0.4, 6.0, 100000, "2027-01-15")


def test_stale_quarter_falls_back_and_loss_year_gives_no_percent():
    stale = C.row("X", INFO, _q(["2025-06-30", "2024-06-30"], [2, 1], [2, 1]), None, TODAY)
    assert (stale["quarter"], stale["sales_yoy"], stale["margin"], stale["margin_prev"], stale["next_results"]) == (None, 30.0, 5.0, None, None)
    loss = C.row("X", INFO, _q(["2026-09-30", "2025-09-30"], [120, 100], [6, -5]), None, TODAY)
    assert loss["profit_yoy"] is None and loss["sales_yoy"] == 20.0


def test_foreign_currency_reporter_has_no_mixed_ratios_and_nan_is_blank():
    r = C.row("X", {**INFO, "financialCurrency": "USD", "trailingPE": float("nan")}, None, None, TODAY)
    assert r["pb"] is None and r["fcf_yield"] is None and r["pe"] is None and r["roe"] == 18.0


def _r(sym, **k):
    return {"symbol": sym, "name": sym, "sector": "Energy", "pe": 20, "pb": 2, "fcf_yield": 1, "roe": 10, "debt_eq": 1,
            "sales_yoy": 5, "profit_yoy": 5, "margin": 10, "margin_prev": 9, **k}


def test_screens_and_missing_numbers():
    p = F.build([_r("VAL", pe=8, pb=1, fcf_yield=6), _r("GRO", sales_yoy=16, profit_yoy=21), _r("QUA", roe=16, debt_eq=0.4),
                 _r("WEAK", sales_yoy=-1, margin=8), _r("GAP", pe=8, pb=1, fcf_yield=None), _r("LOSS", pe=-5, pb=1, fcf_yield=9),
                 _r("BANK", sector=F.LENDERS, pe=8, pb=1, fcf_yield=None, roe=16, debt_eq=None), _r("BANK2", sector=F.LENDERS, pe=12)], 8, "t")
    s = {r["symbol"]: [k for k, v in r["screens"].items() if v] for r in p["rows"]}
    assert s == {"VAL": ["value"], "GRO": ["growth"], "QUA": ["quality"], "WEAK": ["weak"], "GAP": [], "LOSS": [],
                 "BANK": ["value", "quality"], "BANK2": []}
    by = {r["symbol"]: r for r in p["rows"]}
    assert by["GAP"]["screens"]["value"] is None and by["LOSS"]["screens"]["value"] is None  # no answer, not a pass
    assert p["sectors"]["Energy"]["pe"] == 20 and p["sectors"][F.LENDERS]["n"] == 2
    assert all(0 <= r["score"] <= 100 for r in p["rows"]) and p["rows"][0]["score"] == max(r["score"] for r in p["rows"])


def test_payload_keeps_the_last_good_file_and_retries(monkeypatch):
    monkeypatch.setattr(F, "_ST", {"payload": None, "next_at": 0.0, "error": None})
    calls = []

    def bad():
        calls.append(1)
        raise OSError("down")
    monkeypatch.setattr(F, "_fetch", bad)
    assert F.payload(1000)["rows"] == [] and "down" in F.payload(1100)["last_error"] and len(calls) == 1
    monkeypatch.setattr(F, "_fetch", lambda: {"rows": [1]})
    assert F.payload(1301) == {"rows": [1], "last_error": None}
    monkeypatch.setattr(F, "_fetch", bad)
    p = F.payload(1301 + F.FRESH_S)
    assert p["rows"] == [1] and p["last_error"]


@pytest.mark.parametrize("ok,code", [(9, 0), (7, 1)])
def test_collector_refuses_a_half_empty_file(tmp_path, monkeypatch, ok, code):
    import types
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace())
    monkeypatch.setattr(C.json, "load", lambda f: {"symbols": [f"S{i}.NS" for i in range(10)]})
    monkeypatch.setattr(C, "fetch", lambda s, today, yf: C.row(s, INFO, None, None, today) if int(s[1:]) < ok else None)
    out = tmp_path / "f.json"
    assert C.main(["--out", str(out)]) == code
    assert len(json.loads(out.read_text())["rows"]) == ok


def test_page_tab_speed_check_and_no_trade_link(monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(F, "_ST", {"payload": {"rows": [], "made_at_utc": "x"}, "next_at": 9e18, "error": None})
    cl = TestClient(main.app)
    assert cl.get("/fundamentals").json()["made_at_utc"] == "x"
    html = cl.get("/trade-view10").text
    assert "/fundamentals" in html and "method:" not in html and "READ ONLY" in html
    assert "p.open_real_positions" in html and '"open_real_positions"' in open(os.path.join(ROOT, "main.py")).read()
    tabs = open(os.path.join(ROOT, "static", "trade-view-tabs.html")).read()
    assert 'data-v="v10"' in tabs and 'data-src="/trade-view10"' in tabs
    src = open(os.path.join(ROOT, "main.py")).read()
    assert len(re.findall(r"^\s*(?:import|from) fundamentals\b", src, re.M)) == 1  # only the read-only endpoint
    wf = open(os.path.join(ROOT, ".github", "workflows", "fundamentals.yml")).read()
    assert "git push" not in wf and "git commit" not in wf  # a commit to main would restart the bot
