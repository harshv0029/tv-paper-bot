"""B-2241: the bare Kotak account code under its own key is masked in the app, the commit script and the public check job."""
import importlib.util
import json
import re
import subprocess
from pathlib import Path

import pytest

import main

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("redact_b2241", ROOT / "scripts" / "redact_account_ids.py")
red = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(red)
ROW = {"actId": "ZZ9ZZ", "trdSym": "IOB-EQ", "nOrdNo": "261228000000001", "qty": 188, "algId": "NA"}
FORMS = [json.dumps(ROW), json.dumps(ROW, separators=(",", ":")), json.dumps({"raw": json.dumps(ROW)}), json.dumps({"ucc": "ZZ9ZZ"})]


def _sed(text):
    cmd = re.search(r"sed -E '([^\n]*)'\n", (ROOT / ".github/workflows/diag-curl.yml").read_text()).group(1)
    return subprocess.run(["sed", "-E", cmd], input=text, capture_output=True, text=True, check=True).stdout


@pytest.mark.parametrize("text", FORMS)
@pytest.mark.parametrize("mask", [lambda s: main._redact_account_bytes(s.encode()).decode(), main._redact_account_ids, red.redact_text, _sed],
                         ids=["response", "log", "script", "job"])
def test_the_code_is_masked_and_the_rest_is_kept(mask, text):
    out = mask(text)
    assert "ZZ9ZZ" not in out and "***" in out
    json.loads(out)
    if "IOB" in text:
        assert "IOB-EQ" in out and "261228000000001" in out and "188" in out
    assert mask(out) == out


@pytest.mark.parametrize("mask", [main._redact_account_ids, red.redact_text])
def test_a_printed_python_dict_is_masked(mask):
    assert mask(str(ROW)) == str({**ROW, "actId": "***"})


def test_a_dict_value_is_masked_and_empty_or_none_is_left():
    assert main._redact_account_ids({"d": [ROW]})["d"][0] == {**ROW, "actId": "***"}
    assert main._redact_account_ids({"actId": None, "ucc": ""}) == {"actId": None, "ucc": ""}


def test_a_repeated_skip_leaves_the_database_free(tmp_path, monkeypatch):
    """B-2239: the second identical skip writes only the funnel event; the write must not stay open."""
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "s.db"))
    main.init_db()
    conn = main.get_db()
    try:
        for _ in range(2):
            main._log_real_attempt(conn, "IOB.NS", "long", "skipped_no_margin", strategy="x__v1", detail="t")
            assert not conn.in_transaction
        n = conn.execute("SELECT COUNT(*) FROM real_trades").fetchone()[0]
        assert n == 1
    finally:
        conn.close()
