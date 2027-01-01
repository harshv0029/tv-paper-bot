"""B-2347 (user 1-Jan-2027: "Make view 7 viability rule same as view 6", "Do the same for view 8 and 9 too")."""
import datetime as dt
import json
import os
import pathlib
import tempfile
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

import fo_strangle_real
import main
import market_day

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
V6 = [{"name": "Slot 1", "enabled": True, "pf_min": 1.5, "min_trades": 30, "max_hold_hrs": 6.0}]
OWN = [{"name": "Long", "enabled": True, "pf_min": 1.2, "min_trades": 2, "max_hold_hrs": 70}]


@pytest.fixture
def db(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "")
    monkeypatch.setattr(main, "_fno_opt_viab_git_rows", lambda: [])
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO fno_option_viability (slots, saved_at, saved_by) VALUES (?, ?, 'view6')", (json.dumps(V6), time.time()))
        c.commit()
    return TestClient(main.app)


def ts(day, h, mi):
    return dt.datetime(2026, 12, day, h, mi, tzinfo=IST).timestamp()


def test_session_hours_leave_out_nights_weekends_and_holidays():
    assert main._session_hours(ts(23, 9, 15), ts(23, 15, 30)) == 6.25
    assert main._session_hours(ts(23, 14, 30), ts(24, 10, 15)) == 2.0
    assert main._session_hours(ts(24, 14, 30), ts(28, 10, 15)) == 2.0          # 25-Dec and the weekend
    assert main._avg_session_hours([]) is None


@pytest.mark.parametrize("view", [7, 8, 9])
def test_each_view_starts_with_view6_slots_and_then_keeps_its_own(db, view):
    g = db.get(f"/fno-ml-viability?view={view}").json()
    assert g["slots_from_view"] == 6 and [(s["pf_min"], s["min_trades"], s["max_hold_hrs"]) for s in g["slots"]] == [(1.5, 30, 6.0)]
    g = db.post(f"/fno-ml-viability?view={view}", json={"slots": OWN}).json()
    assert g["slots_from_view"] == view and g["slots"][0]["name"] == "Long" and g["slots"][0]["max_hold_hrs"] == 70
    for other in {7, 8, 9} - {view}:
        assert db.get(f"/fno-ml-viability?view={other}").json()["slots_from_view"] == 6
    assert db.get("/fno-option-viability").json()["slots"][0]["name"] == "Slot 1"
    for bad in ([{"name": "x", "enabled": True, "min_trades": 3}], [{"name": "x", "enabled": True, "pf_min": 1, "min_trades": 0}], []):
        assert db.post(f"/fno-ml-viability?view={view}", json={"slots": bad}).status_code == 400


def test_other_views_are_refused(db):
    assert db.get("/fno-ml-viability?view=5").status_code == 400


def test_futures_are_judged_on_every_closed_paper_trade(db):
    tag = main._oiw.TAG_SHOCK
    with closing(main.get_db()) as c:
        cols = {r[1]: r for r in c.execute("PRAGMA table_info(fno_fut_paper_trades)")}
        for i, (net, a, b) in enumerate(((300.0, ts(23, 9, 30), ts(24, 15, 30)), (-100.0, ts(23, 9, 30), ts(23, 15, 30)), (100.0, ts(28, 9, 30), ts(28, 15, 30)))):
            row = {"view": 8, "tag": tag, "status": "closed", "symbol": f"S{i}", "direction": "long", "net_inr": net, "net_pct": net / 100, "opened_ts": a, "close_ts": b}
            row.update({k: (0 if "INT" in r[2] or "REAL" in r[2] else "x") for k, r in cols.items() if r[3] and r[4] is None and not r[5] and k not in row})
            c.execute(f"INSERT INTO fno_fut_paper_trades ({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))
        c.commit()
    v = next(x for x in main.fno_fut_paper(8)["variants"] if x["tag"] == tag)
    assert v["trades"] == 3 and v["pf_net"] == 4.0 and v["avg_held_hrs"] == round((6.0 + 6.25 + 6.0 + 6.0) / 3, 2)
    assert main.fno_ml_viability_get(8)["variants"][tag]["fails"] == {"Slot 1": ["min_trades", "max_hold"]}
    db.post("/fno-ml-viability?view=8", json={"slots": OWN})
    assert main.fno_ml_viability_get(8)["variants"][tag]["admitted_by"] == "Long"


def test_rules_with_real_money_show_their_backtest_and_no_order_reads_these_slots(db):
    ev = main.fno_ml_viability_get(7)["variants"]
    strangle = next(t for t, k in fo_strangle_real.KIND.items() if k == "monthly10")
    assert ev[strangle]["on_backtest"] and ev[strangle]["fails"]["Slot 1"] == ["max_hold"]                # 60 h held, 6 allowed
    ev = main.fno_ml_viability_get(8)["variants"]
    assert ev[market_day.T_HOLN]["on_backtest"] and not ev[market_day.T_HOLB]["on_backtest"]
    root = pathlib.Path(main.__file__).parent
    for f in ("fo_strangle_real.py", "fo_ratio_real.py", "fo_optsale_real.py", "market_day.py", "fo_directional.py", "kotak_real_fo_orders.py"):
        assert "fno_ml_viab" not in (root / f).read_text()


def test_pages_use_the_shared_editor():
    root = pathlib.Path(main.__file__).parent / "static"
    assert 'const VF = ["pf_min", "min_trades", "max_hold_hrs"]' in (root / "viab-slots.js").read_text()
    for v, call in ((7, "viabSlots(7,"), (8, "viabSlots(V,"), (9, "viabSlots(V,")):
        t = (root / f"trade-view{v}.html").read_text()
        assert call in t and 'id="viabbox"' in t and "/static/viab-slots.js" in t and "VS.cell(" in t
