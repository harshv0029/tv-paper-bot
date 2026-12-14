"""B-1898: docs/real_order_log.json held each View 6 event 2-4 times (same ts, different
ids). journal-sync.yml's order-log merge must keep one row per event and still keep
new events whose ids were reused after a Render wipe (B-305). Runs the workflow's jq."""
import json
import os
import re
import shutil
import subprocess

import pytest

WF = os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "journal-sync.yml")

pytestmark = pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")


def _jq_program():
    text = open(WF).read()
    m = re.search(r"jq -s '((?:(?!jq -s ').)*?)'\s+docs/real_order_log\.json /tmp/real-order-log\.json", text, re.S)
    assert m, "real_order_log merge step not found in journal-sync.yml"
    return m.group(1)


def _merge(tmp_path, existing, fetched):
    a = tmp_path / "existing.json"
    b = tmp_path / "fetched.json"
    a.write_text(json.dumps(existing))
    b.write_text(json.dumps({"events": fetched}))
    out = subprocess.run(["jq", "-s", _jq_program(), str(a), str(b)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def _ev(i, ts, sym, event="entry", leg="fo_entry", order_id=None, detail="d"):
    return {"id": i, "ts": ts, "symbol": sym, "kotak_trading_symbol": sym + "X", "leg": leg,
            "event": event, "order_id": order_id, "prev_state": None, "new_state": "placed", "detail": detail}


def test_same_event_under_different_ids_is_kept_once(tmp_path):
    rows = [_ev(13943, 1000.5, "NIFTY"), _ev(13944, 1000.5, "NIFTY"), _ev(27914, 1000.5, "NIFTY")]
    merged = _merge(tmp_path, rows, [])
    assert len(merged) == 1 and merged[0]["id"] == 13943


def test_reused_id_after_wipe_is_still_a_new_event(tmp_path):
    old = [_ev(1, 1000.0, "A.NS")]
    new = [_ev(1, 2000.0, "B.NS")]
    assert [r["symbol"] for r in _merge(tmp_path, old, new)] == ["A.NS", "B.NS"]


def test_distinct_events_at_the_same_second_are_kept(tmp_path):
    rows = [_ev(1, 1000.0, "A.NS", event="entry"), _ev(2, 1000.0, "A.NS", event="sl_placed", leg="sl"),
            _ev(3, 1000.0, "A.NS", detail="other")]
    assert len(_merge(tmp_path, [], rows)) == 3


def test_rerun_does_not_double_append(tmp_path):
    rows = [_ev(1, 1000.0, "A.NS"), _ev(2, 1001.0, "B.NS", order_id="X1")]
    once = _merge(tmp_path, [], rows)
    assert _merge(tmp_path, once, rows) == once and len(once) == 2
