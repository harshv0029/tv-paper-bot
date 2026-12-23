"""B-1792: a holding with no stop is reported, not failed, only between the exchange's stop purge and 09:15 IST. In
market hours (and from 09:15 on) kotak-reconcile and Swing Daily Tracker must still fail. Runs the workflows' own shell."""
import datetime as dt
import json
import pathlib
import subprocess

import pytest
import yaml

import main

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
WF = pathlib.Path(__file__).resolve().parents[1] / ".github" / "workflows"


def _step(wf, name_part):
    steps = next(iter(yaml.safe_load((WF / wf).read_text())["jobs"].values()))["steps"]
    return next(s["run"] for s in steps if name_part in s.get("name", ""))


def _payload(t):
    row = [{"kotak_trading_symbol": "ABC-EQ", "qty": 1, "is_short": False}]
    k = {"ABC-EQ": {"qty": 1, "is_short": False, "raw": {"exSeg": "nse_cm", "prod": "CNC"}}}
    return {"unprotected_positions": row, "unprotected_positions_count": 1, "holdings_unprotected": row,
            **main._unprotected_alarm_split(row, row, k, now_ist=t)}


def _rc(script, payload, tmp_path):
    f = tmp_path / "r.json"
    f.write_text(json.dumps(payload))
    script = script.replace("/tmp/reconcile-result.json", str(f)).replace("/tmp/r.json", str(f))
    env = {"PATH": "/usr/bin:/bin:/usr/local/bin", "GITHUB_STEP_SUMMARY": str(tmp_path / "s.md")}
    return subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True, text=True).returncode


@pytest.mark.parametrize("day,hm,fails", [
    ((2026, 12, 4), (15, 14), True), ((2026, 12, 4), (15, 15), False),     # until 06-Dec-2026 the purge is 15:15
    ((2026, 12, 16), (15, 15), True), ((2026, 12, 16), (15, 29), True),    # from 07-Dec-2026 it is 15:30 (B-1862)
    ((2026, 12, 16), (15, 30), False), ((2026, 12, 16), (19, 58), False),
    ((2026, 12, 17), (4, 59), False), ((2026, 12, 17), (9, 14), False),
    ((2026, 12, 17), (9, 15), True), ((2026, 12, 17), (11, 0), True)])
def test_red_only_in_market_hours(monkeypatch, tmp_path, day, hm, fails):
    monkeypatch.setattr(main, "_tick_open_override", lambda *a, **k: False)
    p = _payload(dt.datetime(*day, *hm, tzinfo=IST))
    rec = _step("kotak-reconcile.yml", "Reconcile real_positions")
    rec = rec[rec.index("RAW_UNPROTECTED="):]
    trk = _step("swing-daily-tracker.yml", "Reconcile + summarise")
    trk = trk[trk.index("HU=$("):]
    assert (_rc(rec, p, tmp_path) == 1) is fails
    assert (_rc(trk, p, tmp_path) == 1) is fails


def test_reconcile_log_push_survives_another_job_pushing_first(tmp_path):
    """Second half of the row: the first push loses the race once; the step must retry instead of failing the run."""
    script = _step("kotak-reconcile.yml", "Commit if changed")
    script = script[script.index("for i in") if "for i in" in script else script.index("git pull"):].rsplit("fi", 1)[0]
    b = tmp_path / "bin"
    b.mkdir()
    (b / "git").write_text(f'#!/bin/bash\n[ "$1" = push ] || exit 0\necho x >> {tmp_path}/n\n'
                           f'[ "$(wc -l < {tmp_path}/n)" -ge 2 ]\n')
    (b / "sleep").write_text("#!/bin/bash\n")
    for f in b.iterdir():
        f.chmod(0o755)
    r = subprocess.run(["bash", "-e", "-c", script], env={"PATH": f"{b}:/usr/bin:/bin", "GITHUB_REF_NAME": "main"})
    assert r.returncode == 0
