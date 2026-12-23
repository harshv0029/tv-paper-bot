"""B-2176: FII / DII / Pro / Client collector. No network: NSE's own file layout as sample text."""
import datetime as dt
import json

import pytest
import yaml

from scripts import fii_dii_collect as F

HEAD = ("Client Type,Future Index Long,Future Index Short,Future Stock Long,Future Stock Short       ,Option Index Call Long,"
        "Option Index Put Long,Option Index Call Short,Option Index Put Short,Option Stock Call Long,Option Stock Put Long,"
        "Option Stock Call Short,Option Stock Put Short,Total Long Contracts      ,Total Short Contracts")
TODAY = dt.date(2026, 12, 22)
# who: (fut long, fut short, call long, put long, call short, put short). The call and put nets are the figures quoted for 22-Dec
# (unverified, used here only); DII is what makes each net add to zero, as open interest must.
FIG = {"Client": (200000, 150000, 1000000, 500000, 818697, 958597), "DII": (50000, 30000, 6000, 50000, 23, 1559),
       "FII": (40000, 160000, 300000, 700000, 466500, 367693), "Pro": (90000, 40000, 500000, 600000, 520780, 522151)}


def oi(day=TODAY, fig=None, head=HEAD, total=True):
    fig = fig or FIG
    rows = [(k, a, b, 1, 1, c, p, cs, ps, 1, 1, 1, 1, 9, 9) for k, (a, b, c, p, cs, ps) in fig.items()]
    if total:
        rows.append(("TOTAL", *(sum(r[i] for r in rows) for i in range(1, 15))))
    title = f'"Participant wise Open Interest (no. of contracts) in Equity Derivatives as on {day:%b %d, %Y}",,,\n'
    return (title + head + "\n" + "\n".join(",".join(map(str, r)) for r in rows) + "\n").encode()


CASH = json.dumps([{"category": "DII **", "date": "22-Dec-2026", "buyValue": "15,000.5", "sellValue": "12,000", "netValue": "3,000.5"},
                   {"category": "FII/FPI *", "date": "22-Dec-2026", "buyValue": "1", "sellValue": "2", "netValue": "-1234.56"}])


def cash(url):
    return (200, CASH.encode()) if url.endswith("fiidiiTradeReact") else (200, b"<html>")


class Nse:
    """Serves a file for every weekday except `closed`; counts what is asked."""

    def __init__(self, closed=(), files=None, other=404):
        self.closed, self.files, self.other, self.asked = set(closed), files or {}, other, []

    def __call__(self, url):
        d = dt.datetime.strptime(url.rsplit("_", 1)[1], "%d%m%Y.csv").date()
        self.asked.append(d)
        if d in self.files:
            return 200, self.files[d]
        return (self.other, b"") if d.weekday() >= 5 or d in self.closed else (200, oi(d))


def run(get, old=None, today=TODAY, **k):
    return F.payload(F.collect(today, get, k.pop("cash_get", cash), 0, old=old, **k), old)


def test_every_participant_and_the_quoted_22_dec_nets():
    p = run(Nse())
    assert (p["client_opt_idx_call_net"], p["client_opt_idx_put_net"]) == (181303, -458597)
    assert (p["fii_opt_idx_call_net"], p["fii_opt_idx_put_net"]) == (-166500, 332307)
    assert (p["pro_opt_idx_call_net"], p["pro_opt_idx_put_net"]) == (-20780, 77849)
    for part in ("fut_idx_net", "opt_idx_call_net", "opt_idx_put_net"):
        assert part == "fut_idx_net" or sum(p[f"{w}_{part}"] for w in F.WHO) == 0
    want = {f"{w}_{x}" for w in ("fii", "dii", "pro", "client") for x in
            ("fut_idx_long", "fut_idx_short", "fut_idx_net", "opt_idx_call_long", "opt_idx_call_short", "opt_idx_call_net",
             "opt_idx_put_long", "opt_idx_put_short", "opt_idx_put_net")}
    assert want <= p.keys() and all(isinstance(p[k], int) for k in want) and all(want <= h.keys() for h in p["history"])
    assert p["client_opt_idx_put_long"] == 500000 and p["client_opt_idx_put_short"] == 958597  # call / put columns not swapped


def test_first_names_still_work():
    prev = dt.date(2026, 12, 21)
    p = run(Nse(files={prev: oi(prev, {**FIG, "FII": (50000, 150000, *FIG["FII"][2:])})}))
    assert (p["fii_fut_idx_long"], p["fii_fut_idx_short"], p["fii_fut_idx_net"], p["fii_fut_idx_net_change"]) == (40000, 160000, -120000, -20000)
    assert p["fii_fut_idx_long_pct"] == 20.0 and p["fii_cash_net_cr"] == -1234.56 and p["dii_cash_net_cr"] == 3000.5
    assert (p["date"], p["oi_date"], p["oi_prev_date"]) == ("2026-12-22", "2026-12-22", "2026-12-21")
    assert p["history"][0]["fii_cash_net_cr"] is None


def test_backfills_90_days_once_and_politely():
    holiday = dt.date(2026, 12, 18)
    g = Nse(closed=[holiday])
    p = run(g)
    assert len(p["history"]) == 90 and all(h["oi_file"] == "full" for h in p["history"]) and "2026-12-18" in p["no_oi_file"]
    g2 = Nse(closed=[holiday])
    tomorrow = run(g2, old=json.loads(json.dumps(p)), today=TODAY + dt.timedelta(days=1))
    assert set(g2.asked) <= {TODAY + dt.timedelta(days=1), holiday} | {d for d in g2.asked if d.weekday() >= 5} and len(g2.asked) < 10
    assert tomorrow["oi_prev_date"] == "2026-12-22" and len(tomorrow["history"]) == 90


def test_time_budget_keeps_the_newest_days_and_the_next_run_resumes(monkeypatch):
    t = iter(range(10 ** 6))
    monkeypatch.setattr(F.time, "time", lambda: float(next(t)))
    p = run(Nse(), deadline=5.0)
    assert p["oi_date"] == "2026-12-22" and p["oi_prev_date"] == "2026-12-21" and len(p["history"]) < 20
    assert "time budget reached" in p["sources"]["participant_oi"]["proof"]
    assert len(run(Nse(), old=p)["history"]) == 90


def test_run_before_publication_keeps_the_two_newest_full_days():
    old = run(Nse(), today=TODAY - dt.timedelta(days=1), cash_get=lambda u: (0, b""))
    p = run(Nse(closed=[TODAY]), old=old)
    assert p["date"] == "2026-12-22" and p["fii_cash_net_cr"] == -1234.56 and p["client_opt_idx_call_net"] is None and p["oi_file"] is None
    assert (p["oi_date"], p["oi_prev_date"]) == ("2026-12-21", "2026-12-18") and "2026-12-22" not in p["no_oi_file"]
    assert "not published yet" in p["sources"]["participant_oi"]["proof"]
    later = run(Nse(), old=p)
    assert later["client_opt_idx_call_net"] == 181303 and later["fii_cash_net_cr"] == -1234.56


def test_missing_or_renamed_column_is_null_with_a_proof_line():
    f = oi(head=HEAD.replace("Option Index Put Long", "Index Option Put Long"))
    p = run(Nse(files={TODAY: f}))
    assert p["fii_opt_idx_put_long"] is None and p["fii_opt_idx_put_net"] is None and p["fii_opt_idx_put_short"] == 367693
    assert p["fii_opt_idx_call_net"] == -166500 and p["oi_file"] == "partial"
    assert "column 'option index put long' missing" in p["sources"]["participant_oi"]["proof"]
    assert run(Nse(), old=p)["fii_opt_idx_put_net"] == 332307  # a partial day is asked again


def test_missing_participant_and_wrong_total_are_reported():
    p = run(Nse(files={TODAY: oi(fig={k: v for k, v in FIG.items() if k != "Pro"})}))
    assert p["pro_opt_idx_call_net"] is None and p["fii_opt_idx_call_net"] == -166500 and "no PRO row" in p["sources"]["participant_oi"]["proof"]
    bad = oi().replace(b"\nFII,40000,", b"\nFII,40001,")
    assert "TOTAL says" in run(Nse(files={TODAY: bad}))["sources"]["participant_oi"]["proof"]


def test_net_change_is_null_while_a_day_between_is_unknown():
    gap = dt.date(2026, 12, 21)
    p = run(Nse(files={gap: b"<html>Access Denied</html>"}))
    assert p["oi_prev_date"] == "2026-12-18" and p["fii_fut_idx_net_change"] is None and "unreadable" in p["sources"]["participant_oi"]["proof"]


def test_each_source_fails_alone_and_a_refusal_is_not_hammered():
    calls = []
    p = run(lambda u: calls.append(u) or (403, b""))
    assert p["fii_fut_idx_long"] is None and p["fii_cash_net_cr"] == -1234.56 and len(calls) <= 6
    assert "403" in p["sources"]["participant_oi"]["proof"] and not p["no_oi_file"]

    def boom(url):
        raise RuntimeError("x")
    p = run(Nse(), cash_get=boom)
    assert p["fii_fut_idx_net"] == -120000 and p["dii_cash_net_cr"] is None and not p["sources"]["cash"]["ok"]
    assert run(Nse(), cash_get=lambda u: (200, b"<html>"))["fii_cash_net_cr"] is None


def test_file_for_another_day_is_refused():
    p = run(Nse(files={TODAY: oi(dt.date(2026, 12, 18))}))
    assert p["client_opt_idx_call_net"] is None and "is dated 2026-12-18" in p["sources"]["participant_oi"]["proof"]


def test_history_kept_and_null_never_overwrites():
    old = {"date": "2026-12-22", "fii_cash_net_cr": 7.0, "history": [{"date": "2026-12-18", "dii_cash_net_cr": 5.0}]}
    p = F.payload({"rows": {"2026-12-22": {"fii_cash_net_cr": None, "dii_cash_net_cr": 2.0}}, "sources": {}}, old)
    assert p["fii_cash_net_cr"] == 7.0 and p["dii_cash_net_cr"] == 2.0 and p["history"][0]["dii_cash_net_cr"] == 5.0


def test_unreadable_store_is_never_overwritten(monkeypatch, tmp_path):
    class S:
        def get(self, name, dest):
            raise RuntimeError("download failed")

        def put(self, *a):
            raise AssertionError("overwrote the history")
    monkeypatch.setattr(F, "ReleaseStore", S)
    monkeypatch.setattr(F, "collect", lambda *a, **k: {"rows": {"2026-12-22": {"fii_cash_net_cr": 1.0}}, "sources": {}})
    with pytest.raises(RuntimeError):
        F.main(["--publish", "--out", str(tmp_path / "o.json")])


def test_workflow_runs_in_the_evening_within_its_limit_and_makes_no_commit():
    doc = yaml.safe_load(open(".github/workflows/market-history.yml"))
    j = doc["jobs"]["fii_dii"]
    assert j["needs"] == "prepare" and "git" not in " ".join(s.get("run", "") for s in j["steps"]).split()
    assert F.BUDGET_S < j["timeout-minutes"] * 60 - 120
    m, h = map(int, doc[True]["schedule"][0]["cron"].split()[:2])
    assert (h * 60 + m + 330) % 1440 >= 20 * 60 + 30  # IST
