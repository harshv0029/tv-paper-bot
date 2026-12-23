"""B-2180 (user 2026-12-23): a book share cell at PFnet 1.00 or lower on the bot's own stocks at 0.8% cost takes no new real money. It
stays wired on paper, its open positions are managed as before, and a better number in the file opens it again."""
import inspect
import json
import re
import sys
from contextlib import closing
from unittest.mock import patch

import pytest

import index_intraday
import main
import strategy_registry as sr

sys.path.insert(0, "scripts")
import own_list_pfnet_refresh as refresh  # noqa: E402

FILE = json.load(open("docs/own_list_pfnet.json"))
CELLS = {r[0]: r for r in FILE["rows"]}
SHUT = {t for t, r in CELLS.items() if r[2] <= 1.0}
BAD, GOOD = sorted(SHUT)[0], sorted(CELLS.keys() - SHUT)[0]


def verdict(t):
    return main._viability_verdict(t, check_switch=False)


@pytest.fixture(autouse=True)
def rule_on(monkeypatch):
    """The rule is off in the bot since the user's 2026-12-23 "Remove the 478 block"; these tests keep it working for a later yes."""
    monkeypatch.setattr(main, "OWN_LIST_CLOSES_REAL", True)


@pytest.fixture
def admit(monkeypatch):
    """View 1 admits every cell of the file, as today."""
    monkeypatch.setattr(sr, "VIABLE_OVERRIDES", set(CELLS))
    monkeypatch.setattr(main, "_load_viable_overrides", lambda *a, **k: sr.VIABLE_OVERRIDES)


@pytest.fixture
def use(monkeypatch, tmp_path):
    """Point the gate at another file; None = no file."""
    def go(content):
        p = tmp_path / "own.json"
        if content is not None:
            p.write_text(content if isinstance(content, str) else json.dumps(content))
        monkeypatch.setattr(main, "OWN_LIST_FILE", str(p))
        monkeypatch.setattr(main, "_OWN_LIST", {"mtime": None, "rows": {}, "meta": {}, "error": None})
    return go


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    with closing(main.get_db()) as c:
        yield c


def test_exactly_478_close_and_427_stay_as_they_were(admit, use):
    now = {t: verdict(t) for t in CELLS}
    use(None)
    before = {t: verdict(t) for t in CELLS}
    assert len(CELLS) == 905 and set(before.values()) == {(True, "override")}
    assert {t for t, v in now.items() if v == (False, "own_list_below_floor")} == SHUT and len(SHUT) == 478
    assert sum(now[t] == before[t] for t in CELLS) == 427


def test_switched_off_no_cell_is_closed(admit, db, monkeypatch):
    assert re.search(r"^OWN_LIST_CLOSES_REAL = False$", open("main.py").read(), re.M)  # as shipped
    monkeypatch.setattr(main, "OWN_LIST_CLOSES_REAL", False)
    assert {verdict(t) for t in CELLS} == {(True, "override")}
    db.execute("INSERT INTO strategy_viable_stack (created_at, label, names) VALUES (1, 'x', ?)", (json.dumps([BAD, GOOD]),))
    db.commit()
    out = main.viable_strategy_names()
    assert set(out["names"]) == {BAD, GOOD} and out["own_list_closed"] == 0
    assert main._live_entry_gate_summary_build(db)["own_list"] is None
    monkeypatch.setattr(sr, "VIABLE_OVERRIDES", set())
    monkeypatch.setattr(sr, "VIABLE_STACK_ACTIVE", False)
    monkeypatch.setattr(main, "REAL_ENTRY_REQUIRES_EXPLORER_STACK", True)  # conftest unsets it
    assert verdict(BAD) == (False, "no_stack")  # View 1 still decides


def test_raw_numbers_only():
    assert set(FILE) == {"about", "run_date", "cost_pct", "stocks", "cols", "rows"} and FILE["cost_pct"] == 0.8
    assert all(len(r) == 5 and r[1] >= 30 for r in FILE["rows"])


def test_it_never_opens_anything(monkeypatch, use):
    """Every live tag, with the user's list empty and with this rule reading a file that says PFnet 9 for all of them."""
    monkeypatch.setattr(sr, "VIABLE_OVERRIDES", set())
    monkeypatch.setattr(main, "_load_viable_overrides", lambda *a, **k: sr.VIABLE_OVERRIDES)
    tags = list(main._STRATEGY_TAG_TO_REGISTRY_NAME)
    use(None)
    before = {t: verdict(t) for t in tags}
    use(dict(FILE, rows=[[t, 500, 9.0, "a", "b"] for t in tags]))
    assert {t: verdict(t) for t in tags} == before
    use(dict(FILE, rows=[[t, 500, 0.5, "a", "b"] for t in tags]))
    after = {t: verdict(t) for t in tags}
    assert all(after[t] == before[t] or (before[t][0] and not after[t][0]) for t in tags)


def test_a_changed_number_reopens_a_cell(admit, use, tmp_path):
    use(FILE)
    assert verdict(BAD) == (False, "own_list_below_floor")
    rows = [[t, n, 1.01 if t == BAD else pf, a, b] for t, n, pf, a, b in FILE["rows"]]
    (tmp_path / "own.json").write_text(json.dumps(dict(FILE, rows=rows)))  # same process, file replaced
    main.os.utime(tmp_path / "own.json", (1, 1))
    assert verdict(BAD) == (True, "override")


@pytest.mark.parametrize("n,pf,shut", [(30, 1.0, True), (29, 0.2, False), (30, 1.0001, False)])
def test_edges(admit, use, n, pf, shut):
    use(dict(FILE, rows=[[BAD, n, pf, "a", "b"]]))
    assert verdict(BAD)[0] is not shut and verdict(GOOD) == (True, "override")  # GOOD has no row: as today


@pytest.mark.parametrize("content", [None, "{broken", {"rows": [["x"]]}, dict(FILE, rows=[[BAD, "many", 0.5, "a", "b"]])])
def test_a_missing_or_broken_file_changes_nothing_and_is_visible(admit, use, capsys, db, content):
    use(content)
    assert all(verdict(t) == (True, "override") for t in (BAD, GOOD))
    assert "WARNING B-2180" in capsys.readouterr().out
    gate = main._live_entry_gate_summary_build(db)["own_list"]
    assert gate["error"] and gate["closed"] == 0
    verdict(BAD)
    assert "WARNING" not in capsys.readouterr().out  # said once per file, not per check


def test_the_refusal_has_its_own_status_and_numbers(admit, db):
    n, pf = CELLS[BAD][1:3]
    main._log_real_attempt(db, "A.NS", "B", "skipped_strategy_not_viable", strategy=BAD, detail="x")
    main._log_real_fo_attempt(db, "A:CALL", "B", "skipped_strategy_not_viable", detail=f"swing strategy_tag={BAD}")
    main._log_real_attempt(db, "B.NS", "B", "skipped_strategy_not_viable", strategy="nobody", detail="x")
    rows = db.execute("SELECT status, detail FROM real_trades ORDER BY id").fetchall() + db.execute("SELECT status, detail FROM real_fo_trades").fetchall()
    assert [r[0] for r in rows] == ["skipped_own_list_not_viable", "skipped_strategy_not_viable", "skipped_own_list_not_viable"]
    for r in (rows[0], rows[2]):
        assert f"PFnet {pf:.2f} at 0.8% cost" in r[1] and f"{n} trades" in r[1]
    assert main._entry_reject_flag("skipped_own_list_not_viable") == "viability"
    rej = main._viability_rejections_today(db)
    assert rej["total"] == 3 and {x["strategy"] for x in rej["by_strategy"]} == {BAD, "nobody"}
    assert {k for x in rej["by_strategy"] if x["strategy"] == BAD for k in x["reasons"]} == {"own_list_below_floor"}


def test_the_live_gate_agrees_with_the_entry_path(admit, db):
    main._log_real_attempt(db, "A.NS", "B", "skipped_strategy_not_viable", strategy=BAD, detail="x")
    gate = main._live_entry_gate_summary_build(db)
    assert gate["own_list"]["closed"] == sum(not verdict(t)[0] for t in CELLS) == 478
    assert gate["own_list"]["cells"] == 905 and gate["own_list"]["cost_pct"] == 0.8 and gate["own_list"]["error"] is None
    hint = next(x for x in gate["unlock_hint"]["per_strategy"] if x["strategy"] == BAD)
    assert hint["fixable"] is False and "PFnet" in hint["note"]
    db.execute("INSERT INTO strategy_viable_stack (created_at, label, names) VALUES (1, 'x', ?)", (json.dumps([BAD, GOOD]),))
    db.commit()
    out = main.viable_strategy_names()
    assert out["names"] == [GOOD] and out["own_list_closed"] == 1
    assert "own_list" in open("static/trade-view4.html").read()


def test_paper_is_unchanged(admit, use):
    live = set(main.BOOK_DAILY_CELLS) | set(main.BOOK_BARS_CELLS)
    order = list(main.BOOK_DAILY_CELLS), list(main.BOOK_BARS_CELLS)
    assert SHUT <= live
    assert all(main._is_strategy_wired(t) and main._is_strategy_paper_viable(t) for t in SHUT)
    used = {n for n, f in vars(main).items() if inspect.isfunction(f) and f.__module__ == "main" and "_is_strategy_paper_viable" in f.__code__.co_names}
    assert {"_is_strategy_wired", "_fno_fut_open"} & used and any("fno_fut" in n for n in used)  # Views 8/9 are paper
    use(None)
    assert all(main._is_strategy_wired(t) for t in SHUT) and order == (list(main.BOOK_DAILY_CELLS), list(main.BOOK_BARS_CELLS))


def test_paper_entry_of_a_closed_cell_is_booked_and_the_real_one_refused(admit, db, monkeypatch):
    cell = next(t for t in main.BOOK_DAILY_CELLS if t in SHUT)
    monkeypatch.setattr(main, "BOOK_DAILY_CELLS", {cell: main.BOOK_DAILY_CELLS[cell]})
    monkeypatch.setattr(main, "book_daily_entry_signal", lambda *a, **k: {"entry_price": 100.0, "stop_loss": 95.0, "atr_at_entry": 5.0, "signal_day": "2026-12-21"})
    monkeypatch.setattr(main, "is_real_swing_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "_swing_real_entry_session_open", lambda: True)
    with patch("kotak_real_orders.place_real_entry") as order:
        assert main._book_daily_try_entry(db, "A.NS", None, 1e6, 1.0, "2026-12-22", 1.0)
        order.assert_not_called()
    assert db.execute("SELECT strategy FROM signal_state_swing").fetchone()[0] == cell
    assert db.execute("SELECT COUNT(*) FROM trades WHERE action = 'buy'").fetchone()[0] == 1
    assert "skipped_own_list_not_viable" in [r[0] for r in db.execute("SELECT status FROM real_trades")]


def test_index_option_cells_that_borrow_a_row_are_untouched(admit):
    cells = index_intraday.load_cells()
    cells = [c["tag"] for c in (cells.values() if isinstance(cells, dict) else cells) if c.get("stock_tag") in SHUT]
    assert len(cells) > 400 and {verdict(t) for t in cells} == {(True, "override")}


@pytest.mark.parametrize("tag", [BAD, GOOD])
def test_an_open_real_position_is_sold_as_before(admit, db, tag):
    db.execute("INSERT INTO real_positions_swing (symbol, kotak_trading_symbol, qty, entry_price, entry_order_id, opened_at, day, stop_loss, sl_order_id, "
               "sl_trigger_price, strategy) VALUES ('A.NS', 'A-EQ', 10, 100.0, 'E1', ?, '2026-12-21', 90.0, 'SL1', 90.0, ?)", (main.time.time(), tag))
    db.commit()
    with patch("main._kotak_symbol_still_open", return_value=True), patch("kotak_real_orders.cancel_real_order", return_value={"ok": True}), \
            patch("kotak_real_orders.place_real_exit", return_value={"ok": True, "qty": 10, "fill_price": 95.0, "order_id": "X1", "fill_price_confirmed": True}) as sell:
        main._maybe_place_real_swing_exit(db, "A.NS")
        sell.assert_called_once_with("A-EQ", 10)
    assert db.execute("SELECT COUNT(*) FROM real_positions_swing").fetchone()[0] == 0


def test_no_exit_or_stop_function_reads_the_rule():
    names = {n for n, f in vars(main).items() if inspect.isfunction(f) and f.__module__ == "main"
             and any(x.startswith("_own_list") or x in ("OWN_LIST_REASON", "OWN_LIST_SKIP_STATUS") for x in f.__code__.co_names)}
    assert names and not [n for n in names if re.search(r"exit|stop|_sl_|square|close|cover|sync", n)], names


def test_refresh_script(tmp_path):
    old = dict(FILE, rows=[[BAD, 100, 0.9, "a", "b"], [GOOD, 100, 1.2, "a", "b"]])
    got = {BAD: {"n": 101, "pfnet": 1.1}, GOOD: {"n": 101, "pfnet": 0.9}}
    new = refresh.build(old, got, 249, "2027-01-20", "2027-01-21")
    assert refresh.changes(old, new) == ([BAD], [GOOD]) and new["run_date"] == "2027-01-21"
    refresh.dump(new, str(tmp_path / "f.json"))
    assert json.load(open(tmp_path / "f.json")) == json.loads(json.dumps(new))
    for broken, stocks in ((got, 100), ({BAD: got[BAD]}, 249), (dict(got, **{GOOD: {"n": 50, "pfnet": 2.0}}), 249)):
        with pytest.raises(SystemExit):
            refresh.build(old, broken, stocks, "x", "y")
    assert sum(len(v) for v in refresh.groups(CELLS).values()) == 905
