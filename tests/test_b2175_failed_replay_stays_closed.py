"""B-2175: a tag whose own replay through main.py failed is closed to real money even when the View 1 definition admits it."""
import json
import os

import pytest

import main
import strategy_registry as sr

LINE3 = {"macddiv__line_any__long__1h__atr1d5_w5__nonovl__v2", "macddiv__line_any__long__1h__atr2_w5__nonovl__v2",
         "macddiv__line_any__long__1h__atr3_w5__nonovl__v2"}
ELEVEN = LINE3 | {
    "macddiv__hist_any__long__1h__atr3_w5__nonovl__v2", "envelope__0d05_fade__long__1h__atr6_h18__v1",
    "month__effect__short__15m__atr6_h125__v1", "swingminrr__brk20_gate__short__1h__atr3_rr4__v1",
    "swingminrr__brk20_gatetarget__short__1h__atr3_rr4__v1", "chan_gap__buy_on_gap__long__1d__atr1d5_top10__v1",
    "chan_gap__buy_on_gap__long__1d__fit5_top10__v1", "chan_gap__short_on_gap__short__1d__atr1d5_top10__v1"}


@pytest.fixture
def admit(monkeypatch):
    def go(names):
        monkeypatch.setattr(main, "_load_viable_overrides", lambda: None)
        monkeypatch.setattr(sr, "VIABLE_OVERRIDES", set(names))
        monkeypatch.setattr(sr, "VIABLE_STACK_ACTIVE", True)
    return go


def test_at_b1700_live_costs_every_failed_tag_is_closed_and_every_other_verdict_is_unchanged(admit):
    """At the live product costs (conftest drops them unless the test name has "b1700"). With the View 1 definition saved in git: the failed tags close, nothing else changes, scanning (paper) stays on."""
    row = json.load(open(os.path.join(os.path.dirname(main.__file__), "docs", "viable_stack.json")))
    row = max(next(v for v in row.values() if isinstance(v, list)), key=lambda r: r["id"])
    names = set(main._slots_admit_map(main._stack_slots(row["label"], json.dumps(row.get("names") or []))))
    assert len(names) > 100
    admit(names)
    was_open = set()
    for tag, reg in main._STRATEGY_TAG_TO_REGISTRY_NAME.items():
        ok, why = main._viability_verdict(tag, check_switch=False)
        strat = main._registry_entry(reg)
        if strat is None or strat.metrics is None:
            continue
        if tag in main.REPLAY_FAILED_TAGS or reg in main.REPLAY_FAILED_TAGS:
            assert (ok, why) == (False, "replay_below_floor"), tag
            if reg in names:
                was_open.add(tag)
        elif main._own_list_refusal(tag) and reg in names:
            assert (ok, why) == (False, "own_list_below_floor"), tag  # B-2180
        elif reg in names:
            assert (ok, why) == (True, "override"), tag
    # the index twins (_nifty / _sensex) were already refused by their own stock-tag check
    assert ELEVEN <= {t for t in was_open if "_nifty__" not in t and "_sensex__" not in t}
    assert all(main._is_strategy_wired(t) for t in ELEVEN)  # paper signals go on


def test_an_exit_variant_with_its_own_passing_row_is_not_closed_by_its_base_tag(admit, monkeypatch):
    base, other = sorted(LINE3)[0], next(d.name for d in sr.REGISTRY if d.metrics and d.name not in main.REPLAY_FAILED_TAGS)
    admit({base, other})
    assert main._viability_verdict_for_registry_name(other, base) == (True, "override")
    assert main._viability_verdict_for_registry_name(base, base) == (False, "replay_below_floor")
    assert main._viability_verdict_for_registry_name(base, "some_live_tag") == (False, "replay_below_floor")


def test_view4_hint_does_not_offer_to_open_it():
    tag = sorted(LINE3)[0]
    with main.closing(main.get_db()) as c:
        h = main._viability_unlock_hint(c, {"by_strategy": [{"strategy": tag, "segment": "equity", "count": 3}]})
    e = next(x for x in h["per_strategy"] if x["strategy"] == tag) if "per_strategy" in h else next(
        x for v in h.values() if isinstance(v, list) for x in v if isinstance(x, dict) and x.get("strategy") == tag)
    assert e["fixable"] is False and e["replay_below_floor"] is True and "replay" in e["note"]
