"""B-1822 (user 2026-12-02): View 4-style entry rejects (viability / money / other) per index on View 6 and View 7."""
import os
import tempfile
import time
from contextlib import closing

import pytest

import main

TAG6 = main.FNO_MOMO_VARIANTS[0]["tag"]
TAG6B = main.FNO_MOMO_VARIANTS[1]["tag"]


@pytest.fixture(autouse=True)
def db(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()


def _paper6(c, tag, contract, und):
    c.execute("INSERT INTO fno_momo_paper_trades (tag, day, status, contract, underlying, option_type, opened_ts, "
              "entry_price, peak_price, stop_price) VALUES (?, '2026-12-02', 'open', ?, ?, 'CE', ?, 10, 10, 9)",
              (tag, contract, und, time.time()))


def test_reject_flags_classify_view6_statuses():
    assert main._entry_reject_flag("skipped_option_not_viable") == "viability"
    assert main._entry_reject_flag("skipped_money") == "money"
    assert main._entry_reject_flag("skipped_after_last_entry_time") == "other"


def test_view6_per_index_flags_and_factors(monkeypatch):
    ev = {TAG6: {"admitted_by": None, "fails": {"S1": ["avg_per_trade", "rank"], "S2": ["trades"]}},
          TAG6B: {"admitted_by": "S1", "fails": {"S1": []}}}
    monkeypatch.setattr(main, "_fno_v6_viab_eval", lambda slots, variants: ev)
    monkeypatch.setattr(main, "fno_momo_paper", lambda limit=1, tag="": {"variants": {}})
    with closing(main.get_db()) as c:
        _paper6(c, TAG6, "NIFTY 04-Dec-2026 25000 CE", "NIFTY")
        _paper6(c, TAG6B, "SENSEX 04-Dec-2026 85000 PE", "SENSEX")
        _paper6(c, TAG6B, "SENSEX 04-Dec-2026 85100 PE", "SENSEX")
        main._log_real_fo_attempt(c, "V6:NIFTY 04-Dec-2026 25000 CE", "B", "skipped_option_not_viable",
                                  detail=f"B-1794 no_slot_admits; tag={TAG6}")
        main._log_real_fo_attempt(c, "V6:SENSEX 04-Dec-2026 85000 PE", "B", "confirmed", detail="reason: x")
        main._log_real_fo_attempt(c, "V6:SENSEX 04-Dec-2026 85100 PE", "B", "skipped_money", detail="B-1797 1 lot")
        c.commit()
    d = main.fno_option_rejects(view=6, mode="rolling")
    n, s = d["indices"]["NIFTY"], d["indices"]["SENSEX"]
    assert n["fired"] == 1 and n["placed"] == 0 and n["reject_flags"]["viability"] == 1
    assert n["viability_factors"] == {"trades": 1}  # closest slot (fewest fails)
    assert n["skip_reasons"] == {"option_not_viable": 1}
    assert "blocked" in n["verdict"]
    assert s["fired"] == 2 and s["placed"] == 1 and s["reject_flags"]["money"] == 1
    nm = main._fno_v6_name(TAG6)
    assert n["strategies"][nm]["viable"] is False and n["strategies"][nm]["factors"] == ["trades"]


def test_view7_paper_viability(monkeypatch):
    tag = main._fml.VARIANTS[0]["tag"]
    monkeypatch.setattr(main, "_fno_opt_viab_eval",
                        lambda slots, variants, fails_of=None: {tag: {"admitted_by": None, "fails": {"S1": ["pfnet"]}}})
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO fno_ml_paper_trades (tag, day, structure, underlying, legs, opened_ts, entry_value, "
                  "peak_value, trough_value) VALUES (?, '2026-12-02', 'x', 'BANKNIFTY', '[]', ?, 1, 1, 1)",
                  (tag, time.time()))
        c.commit()
    d = main.fno_option_rejects(view=7, mode="today")
    b = d["indices"]["BANKNIFTY"]
    assert d["paper_only"] and b["fired"] == 1 and b["placed"] == 0
    assert b["reject_flags"]["viability"] == 1 and b["viability_factors"] == {"pfnet": 1}


def test_pages_have_rejects_box():
    for v in (6, 7):
        h = open(os.path.join(os.path.dirname(__file__), "..", "static", f"trade-view{v}.html")).read()
        assert f"/fno-option-rejects?view=${{VIEW}}" in h and f"const VIEW = {v};" in h


def test_b1827_confirmed_entry_counted_from_order_log_when_fo_row_lost(monkeypatch):
    """B-1827: the real_fo_trades row was lost at a deploy boot; the durable order log still has the entry."""
    monkeypatch.setattr(main, "_fno_v6_viab_eval", lambda slots, variants: {})
    monkeypatch.setattr(main, "fno_momo_paper", lambda limit=1, tag="": {"variants": {}})
    with closing(main.get_db()) as c:
        _paper6(c, TAG6, "SENSEX 04-Dec-2026 85000 PE", "SENSEX")
        main._log_real_order_event(c, "V6:SENSEX 04-Dec-2026 85000 PE", "fo_entry", "confirmed",
                                   new_state="confirmed", reason=f"View 6 1_SINGLE_{TAG6} paper entry mirrored")
        c.commit()
    s = main.fno_option_rejects(view=6, mode="rolling")["indices"]["SENSEX"]
    assert s["fired"] == 1 and s["placed"] == 1
    assert s["strategies"][main._fno_v6_name(TAG6)]["placed"] == 1
