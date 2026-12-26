"""B-754 / B-2129: the long history of NSE's participant open interest, and the rule that will be tested on it."""
import datetime as dt
import importlib.util

import numpy as np
import pandas as pd
import yaml

from scripts import participant_oi_history as H
from tests.test_b2176_b_fii_dii_collect import Nse


def _rules():
    s = importlib.util.spec_from_file_location("poe", "docs/research/participant_oi_extremes.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def test_history_goes_back_resumes_and_never_loses_a_day(monkeypatch):
    monkeypatch.setattr(H, "FIRST", dt.date(2026, 1, 1))
    today, nse = dt.date(2026, 12, 22), Nse(closed=[dt.date(2026, 8, 14)])
    one, _ = H.update({}, today, nse, 0)
    assert min(one["days"]) == "2026-01-01" and len(one["days"]) == 253 and "2026-08-14" not in one["days"]   # beyond the 90 days of View 6
    again = Nse()
    two, proof = H.update(one, today + dt.timedelta(days=1), again, 0)
    assert len(two["days"]) == 255 and max(two["days"]) == "2026-12-23" and len(again.asked) < 160   # the new day, the holiday, weekends without a file
    short = H.update(one, today, Nse(closed=[dt.date(2026, 8, 14)], other=403), 0)[0]
    assert short["days"] == one["days"]


def test_workflow_has_its_own_job_with_time_to_spare():
    j = yaml.safe_load(open(".github/workflows/market-history.yml"))["jobs"]["participant_oi_history"]
    text = " ".join(s.get("run", "") for s in j["steps"])
    assert j["timeout-minutes"] * 60 > H.BUDGET_S + 300 and "participant_oi_history.py --publish" in text and "git " not in text


def test_rule_uses_only_known_days_and_enters_on_the_first_day_of_an_extreme():
    m = _rules()
    idx = pd.bdate_range("2024-01-01", periods=400)
    rng = np.random.default_rng(1)
    days = {f"{d:%Y-%m-%d}": {f"{w}_fut_idx_{s}": int(1e5 + rng.integers(0, 5e4)) for w in ("fii", "pro", "client") for s in ("long", "short")} for d in idx}
    full = m.signals(m.ranks(days))
    cut = m.signals(m.ranks(dict(list(days.items())[:350])))
    for k in full:
        assert (full[k].iloc[:350] == cut[k]).all() and (full["against" + k.removeprefix("follow").removeprefix("against")] == -full["follow" + k.removeprefix("follow").removeprefix("against")]).all()
    f = full["followfii"]
    assert set(f.unique()) == {-1, 0, 1} and (f.iloc[:249] == 0).all()
