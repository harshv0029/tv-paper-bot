"""B-2210: NATGASMINI option looks are recorded once a minute, feed the activity watch, and survive a restart in the store."""
import gzip
import json
import types

import pytest

import main
import mcx_strike_log as msl
import nse_fo_chain as nfc
from scripts import mcx_strike_fetch as fetch

T = 1798102380  # 2026-12-24 14:23 IST


def _row(tok, strike, side, exp="21-Jan-2027"):
    return {"pSymbol": tok, "dStrikePrice;": strike * 100.0, "pExpiryDate": exp, "pOptionType": side}


@pytest.fixture
def kotak(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "x.db"))
    monkeypatch.setattr(msl, "STATE", dict(msl.STATE))
    monkeypatch.setattr(msl, "_LAST_STORED", {})
    import datetime as dt
    monkeypatch.setattr(nfc, "_parse_expiry", lambda s: dt.datetime.strptime(s, "%d-%b-%Y").date())
    monkeypatch.setattr(nfc, "select_nse_future", lambda u: ({"instrument_token": "F", "exchange_segment": "mcx_fo"}, None))
    rows = {o: [_row(f"{o}{k}", k, o) for k in range(200, 440, 5)] + [_row(f"{o}old", 320, o, "23-Dec-2026")]
            for o in ("ce", "pe")}
    monkeypatch.setattr(nfc, "_fo_rows", lambda u, ot=None: (rows[ot], None))
    asked = []

    def quotes(toks, seg):
        asked.extend(toks)
        return {t: {"exchange_token": t, "ltp": 318.3 if t == "F" else 13.95, "last_volume": 5000, "open_int": 9000,
                    "depth": {"buy": [{"price": 13.95}], "sell": [{"price": 14.0}]}} for t in toks}
    monkeypatch.setattr(nfc, "quote_batch", quotes)
    return asked


def test_look_covers_both_sides_near_the_price(kotak):
    r = msl.look("NATGASMINI", T)
    assert r["f"][0] == 318.3 and r["x"] == "2027-01-21"
    calls = sorted(k[0] for k in r["k"] if k[1] == "C")
    assert calls == [320 + 5 * i for i in range(-10, 11)] and sum(k[1] == "P" for k in r["k"]) == 21
    assert [320, "C", 13.95, 13.95, 14.0, 5000, 9000] in r["k"]
    assert not any("old" in t for t in kotak)  # an expired contract is never asked


def test_looks_feed_the_activity_watch_and_store_once_a_minute(kotak, monkeypatch):
    monkeypatch.setattr(nfc, "_VOL_SAMPLES", {})
    assert [msl.record(["NATGASMINI"], T + i * 30) for i in range(4)] == [1, 0, 1, 0]
    assert len(nfc._VOL_SAMPLES["ce330"]) == 4  # every look, B-2209


def test_file_paging_and_cut_line(kotak):
    msl.record(["NATGASMINI"], T)
    msl.record(["NATGASMINI"], T + 60)
    with open(f"{msl.folder()}/2026-12-24.jsonl", "a") as f:
        f.write('{"t": 17')
    assert [r["t"] for r in msl.read_local("2026-12-24")] == [T, T + 60]
    out = main.mcx_strike_log_endpoint(day="2026-12-24", after=T)
    assert out["count"] == 1 and out["rows"][0]["t"] == T + 60
    assert main.mcx_strike_log_endpoint(day="2026-12-24", summary=1)["rows"] == []
    with pytest.raises(main.HTTPException):
        main.mcx_strike_log_endpoint(day="../secrets")


def test_old_days_are_removed(kotak):
    for i in range(7):
        msl.record(["NATGASMINI"], T + i * 86400)
    import os
    assert sorted(os.listdir(msl.folder())) == [f"2026-12-{d}.jsonl" for d in (27, 28, 29, 30)]


def test_failure_never_raises_and_is_shown(kotak, monkeypatch):
    monkeypatch.setattr(nfc, "quote_batch", lambda *a: (_ for _ in ()).throw(RuntimeError("quotes error")))
    assert msl.record(["NATGASMINI"], T) == 0
    assert "quotes error" in msl.STATE["last_error"]


def test_loop_runs_in_mcx_hours_only(kotak):
    seen = []
    for live in (False, True):
        m = types.SimpleNamespace(_mcx_session_live=lambda: live, _REAL_OPTION_UNDERLYING=main._REAL_OPTION_UNDERLYING)
        before = msl.STATE["looks"]
        msl.loop(m, sleep=lambda s: None, rounds=1)
        seen.append(msl.STATE["looks"] - before)
    mcx = {v for v in main._REAL_OPTION_UNDERLYING.values() if nfc._UNDERLYING_TO_SEGMENT.get(v, "").startswith("mcx")}
    assert "NATGASMINI" in mcx and seen == [0, len(mcx)]


def test_store_merge_keeps_looks_lost_in_a_restart(tmp_path):
    old, out = tmp_path / "old", tmp_path / "out"
    old.mkdir()
    name = "mcx_strikes__2026-12-24.jsonl.gz"
    with gzip.open(old / name, "wt") as f:
        f.write(json.dumps({"t": 1, "u": "N"}) + "\n" + json.dumps({"t": 2, "u": "N"}) + "\n")
    asked = []
    get = lambda day, after: asked.append(after) or [{"t": 9, "u": "N"}]  # noqa: E731
    assert fetch.run("2026-12-24", str(old), str(out), get) == 0
    with gzip.open(out / name, "rt") as f:
        assert [json.loads(x)["t"] for x in f] == [1, 2, 9]
    assert asked == [2]
    assert fetch.run("2026-12-24", str(old), str(tmp_path / "none"), lambda d, a: None) == 1
    assert not (tmp_path / "none").exists()
