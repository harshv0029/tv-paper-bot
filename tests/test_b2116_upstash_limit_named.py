"""B-2116: the Upstash alert names the limit that is over (21-Dec: red at 22.6% of the day's bytes, no reason given)."""
import json
import os
import subprocess
import sys

import pytest

import main


@pytest.fixture
def use(monkeypatch):
    def _set(totals=(0, 0), today=(330_000_000, 16_000), official=None, storage=None):
        monkeypatch.setattr(main, "_upstash_usage_totals", lambda: ({}, *totals))
        monkeypatch.setattr(main, "_upstash_today_budget", lambda: today)
        monkeypatch.setattr(main, "_upstash_official_parts", lambda now=None: official)
        monkeypatch.setattr(main, "_upstash_storage_frac", lambda: storage)
    return _set


def test_the_carried_over_month_is_named_when_the_day_itself_is_low(use):
    use(totals=(74_000_000, 1000), today=(60_000_000, 16_000))  # 22% of a plain day, but the month is ahead
    top = main._upstash_limits()[0]
    assert top["limit"].startswith("bandwidth today, with this month's") and top["level"] == 2 and top["pct"] == 123.3


@pytest.mark.parametrize("kw,word,level", [
    (dict(totals=(0, 10_000)), "commands today, with", 1),
    (dict(official=((0.95, 95, 100), (0.1, 1, 10))), "bandwidth today against an even share", 2),
    (dict(official=((0.1, 1, 10), (0.7, 70, 100))), "commands today against an even share", 1),
    (dict(storage=0.9), "storage held", 2), (dict(totals=(1, 1), today=(0, 0)), "today, with this month's", 2)])
def test_each_limit_can_be_the_named_one(use, kw, word, level):
    use(**kw)
    top = main._upstash_limits()[0]
    assert word in top["limit"] and top["level"] == level == main._upstash_budget_level()
    json.dumps(main._upstash_limits(), allow_nan=False)


def test_the_split_figures_give_the_same_share_as_before(monkeypatch):
    now = main.dt.datetime(2026, 12, 21, 12, 0)
    monkeypatch.setattr(main, "_UPSTASH_OFFICIAL_BASE", {"day": "2026-12-21", "bytes": 7_000_000_000, "ops": 200_000})
    monkeypatch.setattr(main, "_UPSTASH_OFFICIAL_CACHE", {"data": {"month_bandwidth_bytes": 7_100_000_000, "month_requests": 201_000,
                                                                   "fetched_at_ist": "2026-12-21 11:00"}})
    b, o = main._upstash_official_parts(now)
    assert main._upstash_official_frac(now) == max(b[0], o[0]) and b[1:] == (100_000_000, pytest.approx((9.5e9 - 7e9) / 11))
    monkeypatch.setattr(main, "_UPSTASH_OFFICIAL_CACHE", {"data": None})
    assert main._upstash_official_frac(now) is None


def test_the_workflow_message_names_it(tmp_path):
    y = open(".github/workflows/upstash-usage-check.yml").read()
    code = y.split("cat > flag.py <<'PY'\n")[1].split("          PY\n")[0]
    (tmp_path / "flag.py").write_text("\n".join(ln[10:] for ln in code.splitlines()))
    d = {"day": "d", "status": "critical", "total_bytes": 1, "bytes_pct": 22.6, "daily_budget_bytes": 2, "total_ops": 1, "ops_pct": 1,
         "daily_budget_ops": 1, "families": {}, "limits": [{"limit": "storage held", "used": 9, "allowed": 10, "pct": 90.0, "level": 2},
                                                          {"limit": "commands", "used": 1, "allowed": 10, "pct": 10.0, "level": 0}]}
    for doc, want in ((d, "CRITICAL: storage held: 90.0% (9 of 10)"), ({k: v for k, v in d.items() if k != "limits"}, "limit not named")):
        (tmp_path / "usage.json").write_text(json.dumps(doc))
        r = subprocess.run([sys.executable, "flag.py"], cwd=tmp_path, capture_output=True, text=True, env=dict(os.environ))
        assert r.returncode == 1 and want in r.stdout and "::error::" in r.stdout
