"""B-2164: officer-exit collector and the replay rule that uses it. No network."""
import datetime as dt
import json
import os
import sys

import numpy as np
import pandas as pd
import pytest
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import unwired_rules as U  # noqa: E402
from scripts import officer_exits_collect as C  # noqa: E402

TODAY = dt.date(2026, 12, 22)


@pytest.mark.parametrize("text,want", [
    ("Change in Management XYZ Limited has informed the Exchange that Mr A has resigned as Chief Financial Officer due to personal reasons", ("cfo", "sudden")),
    ("Resignation of Statutory Auditors of the Company with immediate effect", ("auditor", "sudden")),
    ("Mr B, Managing Director, stepped down for personal reasons", ("md", "sudden")),
    ("Cessation of Mr C as Chief Executive Officer upon retirement from services", ("ceo", "named")),
    ("Mr D resigned as CFO and Mr E is appointed as the CFO in his place", ("cfo", "named")),
    ("Resignation of Company Secretary and Compliance Officer", None), ("Resignation of Internal Auditor", None),
    ("Appointment of Mr F as Chief Financial Officer", None), ("Independent Director resigned", None)])
def test_classify(text, want):
    assert C.classify(text) == want


def _row(sym, when, text="Mr A has resigned as Chief Financial Officer"):
    return {"symbol": sym, "desc": "Change in Directors", "an_dt": when, "attchmntText": text}


def test_collect_resumes_and_keeps_failed_windows_open():
    asked = []

    def get(url, bad=()):
        if "from_date" not in url:
            return 200, b""
        d = dt.datetime.strptime(url.rsplit("=", 1)[1], "%d-%m-%Y")
        asked.append(d.date())
        return (403, b"") if d.date() in bad else (200, json.dumps([_row("ABC", f"{d:%d-%b-%Y} 19:05:00"), {"symbol": "Z", "desc": "Dividend"}]).encode())
    bad = TODAY - dt.timedelta(days=3)
    p = C.collect({}, TODAY, TODAY - dt.timedelta(days=11), lambda u: get(u, [bad]), 0)
    assert len(p["items"]) == 3 and len(p["days"]) == 9 and p["items"][-1]["ist"] == "2026-12-22 19:05:00"
    asked.clear()
    p2 = C.collect(json.loads(json.dumps(p)), TODAY, TODAY - dt.timedelta(days=11), get, 0)
    assert asked == [TODAY, bad] and len(p2["items"]) == 4  # the newest days and the failed window only


def test_refusal_stops_and_loses_nothing():
    calls = []
    old = {"items": [{"symbol": "A", "ist": "2026-01-01 10:00:00", "role": "ceo", "kind": "sudden", "text": ""}], "days": ["2026-01-01"]}
    p = C.collect(old, TODAY, dt.date(2021, 1, 1), lambda u: calls.append(u) or (200, b"<html>"), 0)
    assert p["items"] == old["items"] and len(calls) == 1 + C.MAX_FAILS and "stopped" in p["proof"]


def test_signal_is_on_the_bar_before_the_first_open_after_the_news():
    i = pd.bdate_range("2026-01-01", periods=80)
    df = pd.DataFrame({k: np.linspace(200, 100, 80) for k in ("Open", "High", "Low", "Close")} | {"Volume": 1.0}, index=i)
    f = lambda ist, **k: np.flatnonzero(U.precompute(df, "1d", "officer_exit", {"role": "cfo", "below50": 0, "side": "short", **k}, events=[(ist, "cfo")])["sig"])  # noqa: E731
    d = i[60]
    assert list(f(f"{d.date()} 19:05:00")) == [60]                    # evening: short at the next day's open
    assert list(f(f"{d.date()} 08:00:00")) == [59]                    # before the open: short at that day's open
    assert list(f(f"{i[64].date()} 10:00:00", below50=1)) == [64] and not len(f(f"{d.date()} 19:05:00", role="ceo"))


def test_job_makes_no_commit():
    j = yaml.safe_load(open(os.path.join(ROOT, ".github", "workflows", "market-history.yml")))["jobs"]["officer_exits"]
    assert "git" not in " ".join(s.get("run", "") for s in j["steps"]).split() and C.BUDGET_S < j["timeout-minutes"] * 60 - 120
