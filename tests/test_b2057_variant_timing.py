"""B-2057: per-variant timing of the View 6 momo_variants step, shown on /scan-sla."""
import datetime as dt

import main


def test_variant_time_note_and_summary(monkeypatch):
    monkeypatch.setattr(main, "_FNO_VARIANT_TIME", {"day": "", "by_tag": {}, "by_gate": {}})
    now = dt.datetime(2026, 12, 21, 10, 0)
    acc = {}
    main._fno_variant_time_note({"gate": "g1", "tag": "a"}, 2.0, acc, now=now)
    main._fno_variant_time_note({"gate": "g1", "tag": "b"}, 1.0, acc, now=now)
    main._fno_variant_time_note({"gate": "g2", "tag": "c"}, 0.2, acc, now=now)
    main._fno_variant_time_note({"gate": "g1", "tag": "a"}, 4.0, None, now=now)
    assert acc == {"g1": 3.0, "g2": 0.2}
    s = main._fno_variant_time_summary(top=2)
    assert s["variants_timed"] == 3
    assert list(s["slowest_variants"]) == ["a", "b"]
    assert s["slowest_variants"]["a"] == {"runs": 2, "avg_s": 3.0, "max_s": 4.0, "sum_s": 6.0}
    assert s["by_gate"]["g1"]["sum_s"] == 7.0 and list(s["by_gate"])[0] == "g1"
    main._fno_variant_time_note({"gate": "g1", "tag": "a"}, 1.0, None, now=now + dt.timedelta(days=1))
    assert main._fno_variant_time_summary()["variants_timed"] == 1  # new IST day resets


def test_note_never_raises():
    main._fno_variant_time_note(None, "x")  # bad input is swallowed


def test_scan_sla_exposes_variant_timing():
    out = main.scan_sla()
    assert "view6_variant_timing" in out and "by_gate" in out["view6_variant_timing"]
