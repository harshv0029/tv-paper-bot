"""B-2092 (user 2026-12-22): Views 8/9 daily net P&L by variant table; B-1947: git archive + restore of its trades."""
import datetime as dt
import os

import pytest

import fno_futhedge as ffh
import main
from tests.test_b1770_view6_git_copy import _R

T8 = "eqtrig_fut__mirror__both__src__fut1lot__v1"
T9 = "eqtrig_futhedge__atm__both__src__fut1lot_opt1lot__v1"
D22 = dt.datetime(2026, 12, 22, 10, 0, tzinfo=dt.timezone(dt.timedelta(minutes=330))).timestamp()


def _t(sym, view=8, tag=T8, close=None, net=None, pct=None, last=1.0, id_=None, **kw):
    r = {"view": view, "tag": tag, "day": "2026-12-21", "status": "closed" if close else "open", "src_engine": "swing",
         "symbol": sym, "direction": "long", "src_entry_ts": 5.0, "opened_ts": 6.0, "lot_size": 100, "fut_entry": 400.0,
         "last_ts": last, "close_ts": close, "net_inr": net, "net_pct": pct}
    return dict(r, **kw, **({"id": id_} if id_ else {}))


def _db(monkeypatch, tmp_path, rows=()):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "v89d.db"))
    main.init_db()
    with main.closing(main.get_db()) as c:
        main._fno_fut_merge_into_db(c, list(rows))


def _rows():
    with main.closing(main.get_db()) as c:
        return {r["symbol"]: dict(r) for r in c.execute("SELECT * FROM fno_fut_paper_trades")}


def test_daily_cells_are_stamped_on_the_ist_exit_day(monkeypatch, tmp_path):
    late = D22 - 11 * 3600  # 21-Dec 23:00 IST
    _db(monkeypatch, tmp_path, [_t("A", close=D22, net=100.0, pct=1.0), _t("B", close=D22, net=-300.0, pct=-2.0),
                                _t("C", close=late, net=50.0, pct=0.5), _t("D", fut_last=404.0), _t("E"),
                                _t("F", 9, T9, close=D22, net=-7.0, pct=-0.1)])
    d = main.fno_fut_paper(view=8, limit=1)  # the table never depends on the row limit
    v = {x["tag"]: x for x in d["variants"]}[T8]
    assert v["daily"]["2026-12-22"] == {"n": 2, "wins": 1, "net_inr": -200.0, "net_pct": -0.5}
    assert v["daily"]["2026-12-21"] == {"n": 1, "wins": 1, "net_inr": 50.0, "net_pct": 0.5}
    assert v["net_inr"] == round(sum(x["net_inr"] for x in v["daily"].values()), 2) and v["trades"] == 3
    assert v["open_n"] == 2 and v["open_inr"] == ffh.trade_result("long", 100, 400.0, 404.0)["net_inr"]
    assert d["first_day"] == "2026-12-09" and d["today"] == main.ist_now().strftime("%Y-%m-%d")
    v9 = {x["tag"]: x for x in main.fno_fut_paper(view=9)["variants"]}[T9]
    assert list(v9["daily"]) == ["2026-12-22"] and v9["daily"]["2026-12-22"]["net_inr"] == -7.0


def test_empty_table_and_retired_tag(monkeypatch, tmp_path):
    _db(monkeypatch, tmp_path)
    assert all(v["daily"] == {} and v["open_n"] == 0 for v in main.fno_fut_paper(view=8)["variants"])
    with main.closing(main.get_db()) as c:
        main._fno_fut_merge_into_db(c, [_t("A", tag="old_tag", close=D22, net=1.0, pct=0.1)])
    assert "old_tag" in [v["tag"] for v in main.fno_fut_paper(view=8)["variants"]]


def test_open_hedge_without_an_option_mark_is_counted_not_valued():
    r = _t("A", 9, T9, fut_last=404.0, opt_entry=5.0, opt_last=None)
    assert ffh.open_by_tag([r])[T9] == {"open_n": 1, "open_inr": 0.0}


def test_git_restore_after_a_wipe_and_no_clobber_by_id(monkeypatch, tmp_path):
    _db(monkeypatch, tmp_path, [_t("LOCAL")])  # takes id 1
    monkeypatch.setattr(main, "_git_tier_hydrated", set())
    seen = []
    remote = {"rows": [_t("OLD", close=D22, net=9.0, pct=1.0, id_=1)]}
    monkeypatch.setattr(main.requests, "get", lambda url, **k: seen.append(url) or _R(200, remote))
    assert main._fno_fut_git_restore("o/r")
    assert set(_rows()) == {"LOCAL", "OLD"} and seen[0].endswith("/main/docs/tables/fno_fut_paper_trades.json")
    assert "fno_fut_paper_trades" in main._git_tier_hydrated


def test_more_advanced_copy_wins_and_repeat_is_noop(monkeypatch, tmp_path):
    _db(monkeypatch, tmp_path, [_t("A", last=2.0)])
    with main.closing(main.get_db()) as c:
        done = _t("A", close=D22, net=5.0, pct=1.0, last=D22)
        assert main._fno_fut_merge_into_db(c, [done]) == 1
        assert main._fno_fut_merge_into_db(c, [done]) == 0
        assert main._fno_fut_merge_into_db(c, [_t("A", last=1.0)]) == 0  # a stale open copy never reopens a closed trade
    assert _rows()["A"]["status"] == "closed" and len(_rows()) == 1


def test_upstash_restore_merges_over_the_git_rows(monkeypatch, tmp_path):
    """The git archive may fill the table first; the newer Upstash copy must still come in, not be skipped."""
    _db(monkeypatch, tmp_path, [_t("A"), _t("GITONLY")])
    rows = [_t("A", close=D22, net=5.0, pct=1.0, id_=1), _t("NEW", id_=2)]
    monkeypatch.setattr(main, "_upstash_get", lambda k: main.json.dumps({"chunks": 1}) if k.endswith("meta") else "x")
    monkeypatch.setattr(main, "_generic_mirror_decode", lambda m, parts: rows)
    with main.closing(main.get_db()) as c:
        assert main._generic_hydrate_table(c, "fno_fut_paper_trades") is True
    got = _rows()
    assert set(got) == {"A", "NEW", "GITONLY"} and got["A"]["status"] == "closed"


def test_push_loop_runs_the_restore_and_export_waits_for_it(monkeypatch, tmp_path):
    called = []
    monkeypatch.setattr(main, "_git_tier_hydrated", {"fno_ml_paper_trades"})
    monkeypatch.setattr(main, "_GIT_TIER_RETRY_IN_LOOP", False)
    monkeypatch.setattr(main, "_GIT_TIER_PUSH_TABLES", ())
    monkeypatch.setattr(main, "_fno_fut_git_restore", lambda repo: called.append(repo) or True)
    main._git_tier_push_loop(sleep=lambda s: None, rounds=1)
    assert called
    _db(monkeypatch, tmp_path, [_t("A")])
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "u")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "t")
    monkeypatch.setattr(main, "_generic_mirror_hydrated", set())
    with pytest.raises(main.HTTPException):
        main.fno_fut_paper_export()
    main._generic_mirror_hydrated.add("fno_fut_paper_trades")
    assert main.fno_fut_paper_export()["count"] == 1


def test_pages_and_workflow_are_wired():
    root = os.path.dirname(main.__file__)
    for v in (8, 9):
        html = open(os.path.join(root, "static", f"trade-view{v}.html")).read()
        assert 'id="daily"' in html and "LAST=d; daily(d);" in html
    y = open(os.path.join(root, ".github", "workflows", "table-git-sync.yml")).read()
    assert "/fno-fut-paper-export" in y and "tag,src_engine,symbol,src_entry_ts" in y
