"""B-2223: View 4 reads new Kotak transfers from GitHub without a deploy; a bad or older copy never replaces the deployed one."""
import json
import pathlib

import pytest

import main

LOCAL = json.loads(pathlib.Path(main.__file__).with_name("docs").joinpath("real_fund_flows.json").read_text())["flows"]
NEW = {"date": "2099-01-01", "type": "deposit", "amount_inr": 1000.0}


class _Resp:
    def __init__(self, body, ok=True):
        self.body, self.ok = body, ok

    def raise_for_status(self):
        if not self.ok:
            raise main.requests.HTTPError("503")

    def json(self):
        return self.body


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(main, "_FUND_FLOWS_CACHE", {})
    monkeypatch.setattr(main, "_FUND_FLOWS_REMOTE", {"value": None, "next_ts": 0.0})


def _fetch(monkeypatch, resp):
    monkeypatch.setattr(main.requests, "get", lambda *a, **k: resp)
    main._fund_flows_fetch()


def test_new_transfer_shows_without_deploy(monkeypatch):
    base = main._real_fund_flows()["net_deposited_inr"]
    _fetch(monkeypatch, _Resp({"flows": LOCAL + [NEW]}))
    got = main._real_fund_flows()
    assert got["net_deposited_inr"] == round(base + 1000, 2) and got["last_date"] == "2099-01-01"
    assert main._FUND_FLOWS_REMOTE["next_ts"] > main.time.time() + 3000


@pytest.mark.parametrize("body,ok", [
    ({}, False), ({}, True), ([], True), ({"flows": []}, True), ({"flows": LOCAL[:-1]}, True),
    ({"flows": LOCAL + [{**NEW, "amount_inr": "x"}]}, True), ({"flows": LOCAL + [{**NEW, "amount_inr": -5}]}, True),
    ({"flows": LOCAL + [{**NEW, "type": "other"}]}, True), ({"flows": LOCAL + [{**NEW, "date": None}]}, True)])
def test_bad_or_older_copy_keeps_the_deployed_file(monkeypatch, body, ok):
    base = dict(main._real_fund_flows())
    _fetch(monkeypatch, _Resp(body, ok))
    assert main._real_fund_flows() == base


def test_failure_keeps_last_good_and_retries_sooner(monkeypatch):
    _fetch(monkeypatch, _Resp({"flows": LOCAL + [NEW]}))
    _fetch(monkeypatch, _Resp({}, False))
    assert main._real_fund_flows()["last_date"] == "2099-01-01"
    assert main._FUND_FLOWS_REMOTE["next_ts"] <= main.time.time() + 600


def test_refresh_runs_in_background_at_most_once_when_due(monkeypatch):
    started = []

    class _T:
        def __init__(self, target, **k):
            assert k["daemon"] and target is main._fund_flows_fetch

        def start(self):
            started.append(1)
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    monkeypatch.setattr(main.threading, "Thread", _T)
    main._fund_flows_refresh()
    main._fund_flows_refresh()
    assert started == [1]
