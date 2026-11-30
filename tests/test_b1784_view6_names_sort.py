"""B-1784 (user 2026-11-30): View 6 shows one distinct name per variant and every column of the daily
variant x day table (and the trades table) sorts on a header click. Run: pytest tests/test_b1784_view6_names_sort.py"""
import pathlib
import re

import main

HTML = (pathlib.Path(__file__).resolve().parent.parent / "static" / "trade-view6.html").read_text()
UNIV = {"fno_mostactive_momo": "MostActive", "fno_atmchain_momo": "ATM±10", "fno_atm10top5_momo": "ATM±10+Top5"}


def _vname(tg):  # mirrors vname() in the page
    p = tg.split("__")
    return f"{UNIV.get(p[0], p[0])} · {re.sub(r'^atm10_', '', p[1])} · {p[4]}" if len(p) >= 5 else tg


def test_every_variant_name_is_distinct():
    tags = [v["tag"] for v in main.FNO_MOMO_VARIANTS] + [v["tag"] for v in main.FNO_MOMO_RETIRED_VARIANTS]
    names = [_vname(t) for t in tags]
    assert len(names) == len(set(names)) == len(set(tags))
    for k, v in UNIV.items():
        assert f'{k}: "{v}"' in HTML


def test_tables_sortable_and_names_used():
    assert 'class="sortable" id="mtable"' in HTML and 'class="sortable" id="ptable"' in HTML
    assert 'sortTable("mtable")' in HTML and 'sortTable("ptable")' in HTML
    assert "esc(vname(tg))" in HTML and "ACTIVE: fast 5-15 min" not in HTML
    assert "Seen %" in HTML and "premium actually seen on the exit tick" in HTML
