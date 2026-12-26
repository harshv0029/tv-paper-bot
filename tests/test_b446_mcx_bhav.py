"""B-446: the collector of MCX's daily price file. No network."""
import csv
import datetime as dt
import gzip
import json
import os
import sys

import pytest
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from scripts import mcx_bhav_collect as C  # noqa: E402

DAY = dt.date(2026, 12, 22)


def row(kind="FUTCOM", sym="CRUDEOILM", exp="19JAN2027", vol="1200", **k):
    return {"__type": "x", "InstrumentName": kind, "Symbol": sym + "  ", "ExpiryDate": exp, "OptionType": k.get("right", "-"), "StrikePrice": k.get("strike", "0.00"),
            "Open": "5,010.0", "High": "5050", "Low": "4990", "Close": "5033", "PreviousClose": "5000", "Volume": vol, "OpenInterest": "77"}


def body(*rows):
    return json.dumps({"d": {"Data": list(rows)}}).encode()


def test_parse_keeps_all_futures_and_traded_options_of_our_names():
    got = C.parse(body(row(), row("FUTCOM", "MENTHAOIL", vol="0"), row("OPTFUT", "CRUDEOILM", right="CE", strike="5000"),
                       row("OPTFUT", "CRUDEOILM", vol="0", right="PE", strike="5000"), row("OPTFUT", "ZINC", right="CE")), DAY)
    assert [(r[1], r[2], r[4]) for r in got] == [("FUTCOM", "CRUDEOILM", ""), ("FUTCOM", "MENTHAOIL", ""), ("OPTFUT", "CRUDEOILM", "CE")]
    assert dict(zip(C.COLS, got[0])) == {"day": "2026-12-22", "kind": "FUTCOM", "symbol": "CRUDEOILM", "expiry": "2027-01-19", "right": "", "strike": "",
                                         "open": 5010.0, "high": 5050.0, "low": 4990.0, "close": 5033.0, "prev_close": 5000.0, "volume": 1200.0, "oi": 77.0}


@pytest.mark.parametrize("raw", [b"<html>denied</html>", b'{"d": null}', b'{"Message": "x"}', json.dumps({"d": {"Data": [{"Foo": 1}]}}).encode()])
def test_anything_else_is_a_failure_not_a_holiday(raw):
    with pytest.raises(ValueError):
        C.parse(raw, DAY)


def test_collect_resumes_holidays_count_and_refusals_stay_open():
    asked = []

    def post(d):
        asked.append(d)
        return (403, b"") if d == DAY - dt.timedelta(days=1) else (200, body(*([] if d.day in (22, 15) else [row()])))
    rows, read, _ = C.collect({"2026-12-18"}, DAY, dt.date(2026, 12, 14), post, 0)
    assert asked == [dt.date(2026, 12, d) for d in (22, 21, 17, 16, 15, 14)]  # weekend and the known day are skipped
    assert read == {"2026-12-17", "2026-12-16", "2026-12-15", "2026-12-14"} and len(rows) == 3  # 22nd empty = late, 15th = holiday


def test_a_blocked_site_stops_early():
    n = []
    rows, read, proof = C.collect(set(), DAY, dt.date(2021, 1, 1), lambda d: n.append(d) or (403, b""), 0)
    assert len(n) == C.MAX_FAILS and not rows and not read and "HTTP 403" in proof


def test_publish_merges_the_year_file_and_marks_days_last(tmp_path, monkeypatch):
    kept, order = {}, []

    class Store:
        def get(self, name, dest):
            if name not in kept:
                return False
            open(dest, "wb").write(kept[name])
            return True

        def put(self, path, name):
            order.append(name)
            kept[name] = open(path, "rb").read()
    monkeypatch.setattr(C, "ReleaseStore", Store)
    monkeypatch.setattr(C, "session_post", lambda: lambda d: (200, body(row(vol=str(d.day)))))
    monkeypatch.setattr(C.time, "sleep", lambda s: None)
    monkeypatch.setattr(C, "asof_day", lambda: DAY)
    C.main(["--publish", "--start", "2026-12-21", "--dir", str(tmp_path / "a")])
    monkeypatch.setattr(C, "asof_day", lambda: DAY + dt.timedelta(days=1))
    C.main(["--publish", "--start", "2026-12-21", "--dir", str(tmp_path / "b")])
    (tmp_path / "f").write_bytes(kept["mcx_bhav__2026.csv.gz"])
    assert [r["day"] for r in csv.DictReader(gzip.open(tmp_path / "f", "rt"))] == ["2026-12-21", "2026-12-22", "2026-12-23"]
    assert order == ["mcx_bhav__2026.csv.gz", "mcx_bhav_days.json"] * 2


def test_the_evening_run_has_the_job_and_never_commits():
    job = yaml.safe_load(open(os.path.join(ROOT, ".github/workflows/market-history.yml")))["jobs"]["mcx_bhav"]
    runs = " ".join(s.get("run", "") for s in job["steps"])
    assert "mcx_bhav_collect.py --publish" in runs and "git push" not in runs
