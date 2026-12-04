"""B-1879 (user 2026-12-04): View 6 shows per strategy why a fired, viable entry was not sent to Kotak."""
import os
import tempfile
import time
from contextlib import closing

import pytest

import main

TAG = main.FNO_MOMO_VARIANTS[0]["tag"]
CON = "NIFTY 08-Dec-2026 25950 CE"


@pytest.fixture(autouse=True)
def db(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "_fno_opt_viab_eval", lambda slots, variants: {TAG: {"admitted_by": "S1", "fails": {}}})
    monkeypatch.setattr(main, "fno_momo_paper", lambda limit=1, tag="": {"variants": {}})


def test_budget_skip_without_tag_maps_to_strategy_via_paper_contract():
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO fno_momo_paper_trades (tag, day, status, contract, underlying, option_type, opened_ts, "
                  "entry_price, peak_price, stop_price) VALUES (?, '2026-12-04', 'open', ?, 'NIFTY', 'CE', ?, 100, 100, 95)",
                  (TAG, CON, time.time()))
        main._log_real_fo_attempt(c, main.FNO_V6_REAL_LEG_PREFIX + CON, "B", "skipped_entry_risk_over_loss_budget",
                                  detail="B-1323 1-lot risk Rs650.00 (lot 65 x 100 x 10.0%) > budget left Rs482.96")
        c.commit()
    s = main.fno_option_rejects(view=6, mode="rolling")["indices"]["NIFTY"]["strategies"][main._fno_v6_name(TAG)]
    assert s["real_skips"] == 1 and s["viable"] is True
    assert s["last_skip"]["reason"] == "entry_risk_over_loss_budget"
    assert "Rs650.00" in s["last_skip"]["detail"] and s["last_skip"]["ist"].endswith("IST")


def test_page_renders_last_skip():
    html = open(os.path.join(os.path.dirname(main.__file__), "static", "trade-view6.html")).read()
    assert "last_skip" in html and "not sent to Kotak" in html
