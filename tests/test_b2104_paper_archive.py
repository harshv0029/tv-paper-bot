"""B-2104 (2026-12-22): paper tables came back ~3 weeks old after a restart, because Upstash refuses their writes once the
month is ahead of its budget. Git archive + restore for the histories; the small state tables keep writing."""
import json

import pytest
from fastapi import HTTPException

import main
from tests.test_b1770_view6_git_copy import _R

NEWS = dict(symbol="A.NS", direction="long", tag="t", entry_price=10.0, stop_price=9.0)
MCX = dict(tag="t", symbol="GOLDM", direction="long", tf="1h", sig_bar_ts="x", entry_px=5.0)
ZZP = dict(tag="t", symbol="A.NS", signal_day="2026-01-01", entry_day="2026-01-02", qty=1, entry_px=5.0, stop_px=4.0, atr=1.0, ref_close=5.0, vix=21.0, sizable=1)
I15 = dict(tag="t", symbol="A.NS", day="2026-01-02", entry_px=5.0, stop_px=4.0)
RCT = dict(src_table="real_positions", direction="long", kotak_trading_symbol="A-EQ", deleted_ts=9.0)
BASE = {"news_trades": dict(NEWS, opened_ts=100.5), "news_paper_variants": dict(NEWS, opened_ts=100.5),
        "mcx_intraday_paper_trades": dict(MCX, opened_ts=100.5), "index_intraday_paper_trades": dict(MCX, opened_ts=100.5),
        "real_closed_trades": dict(RCT, opened_at=100.5), "zigzag_paper_trades": dict(ZZP, opened_ts=100.5),
        "indicator15_paper": dict(I15, opened_ts=100.5), "utbot_paper": dict(I15, bar="2026-01-02 10:45", risk=1.0, opened_ts=100.5)}
OPEN = {t: "pending" if t == "real_closed_trades" else "open" for t in BASE}
DONE = {t: dict(status="resolved", resolved_ts=200.0) if t == "real_closed_trades" else dict(status="closed", close_ts=200.0)
        for t in BASE}


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "a.db"))
    main.init_db()
    monkeypatch.setattr(main, "_git_tier_hydrated", set())
    monkeypatch.setattr(main, "_generic_mirror_hydrated", set())
    with main.closing(main.get_db()) as c:
        yield c


def _status(c, t):
    return [r["status"] for r in c.execute(f"SELECT status FROM {t} ORDER BY id")]


def test_every_archived_table_is_covered():
    assert set(BASE) == set(main._PAPER_ARCHIVE_KEYS)
    wf = open(".github/workflows/table-git-sync.yml").read()
    for t, keys in main._PAPER_ARCHIVE_KEYS.items():
        assert f"{t} {','.join(keys)}\n" in wf


@pytest.mark.parametrize("t", sorted(BASE))
def test_closed_beats_open_in_either_order(db, t):
    old, new = dict(BASE[t], status=OPEN[t], id=1), dict(BASE[t], id=7, **DONE[t])
    assert main._paper_archive_merge(db, t, [old]) == 1
    assert main._paper_archive_merge(db, t, [new]) == 1
    assert main._paper_archive_merge(db, t, [old, new]) == 0  # the stale copy changes nothing
    assert _status(db, t) == [DONE[t]["status"]]


@pytest.mark.parametrize("t", sorted(BASE))
def test_restore_after_a_wipe_keeps_the_local_row_with_the_same_id(db, monkeypatch, t):
    ts = "opened_at" if t == "real_closed_trades" else "opened_ts"
    other = {ts: 500.0, **({"sig_bar_ts": "y"} if "intraday" in t else {"signal_day": "2026-02-02"} if t.startswith("zigzag") else {"day": "2026-02-03"} if t.startswith("indicator15") else {"bar": "z"} if t.startswith("utbot") else {})}
    main._paper_archive_merge(db, t, [dict(BASE[t], status=OPEN[t], **other)])  # takes id 1
    body = {"rows": [dict(BASE[t], id=1, **DONE[t])]}
    monkeypatch.setattr(main.requests, "get", lambda url, **k: _R(200, body) if url.endswith(f"/{t}.json") else _R(404))
    assert main._paper_archive_restore("o/r") == 0
    assert sorted(_status(db, t)) == sorted([OPEN[t], DONE[t]["status"]])


def test_a_signal_reopened_after_a_restart_keeps_the_first_open(db):
    t = "mcx_intraday_paper_trades"
    main._paper_archive_merge(db, t, [dict(BASE[t], opened_ts=900.0, entry_px=8.0, status="closed", close_ts=950.0)])
    main._paper_archive_merge(db, t, [dict(BASE[t], status="open")])
    assert [tuple(r) for r in db.execute(f"SELECT entry_px, opened_ts, status FROM {t}")] == [(5.0, 100.5, "open")]


def test_script_key_accepts_a_text_bar_time():
    import importlib.util
    sp = importlib.util.spec_from_file_location("mpa", "scripts/merge_paper_archive.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    assert len(m.merge([dict(tag="t", sig_bar_ts="2026-12-22 10:00")], [dict(tag="t", sig_bar_ts="2026-12-22 10:00")],
                       ["tag", "sig_bar_ts"])) == 1


def test_one_failed_fetch_is_retried_and_stops_no_other(db, monkeypatch):
    monkeypatch.setattr(main.requests, "get", lambda url, **k: _R(500) if "news_trades" in url else _R(404))
    assert main._paper_archive_restore("o/r") == 1 and "news_trades" not in main._git_tier_hydrated


@pytest.mark.parametrize("t", sorted(BASE))
def test_stale_upstash_copy_never_reopens_a_closed_row(db, monkeypatch, t):
    main._paper_archive_merge(db, t, [dict(BASE[t], **DONE[t])])
    monkeypatch.setattr(main, "_upstash_get", lambda k: json.dumps({"chunks": 1, "format": "rowchunks"})
                        if k.endswith("meta") else "part")
    monkeypatch.setattr(main, "_generic_mirror_decode", lambda m, p: [dict(BASE[t], status=OPEN[t], id=1)])
    assert main._generic_hydrate_table(db, t)
    assert _status(db, t) == [DONE[t]["status"]]


def test_stale_upstash_views89_row_never_reopens_a_closed_trade(db, monkeypatch):
    r = dict(view=8, tag="t", day="d", src_engine="swing", symbol="A", direction="long", src_entry_ts=5.0, opened_ts=6.0,
             lot_size=1, fut_entry=4.0)
    main._fno_fut_merge_into_db(db, [dict(r, status="closed", close_ts=9.0)])
    monkeypatch.setattr(main, "_upstash_get", lambda k: json.dumps({"chunks": 1, "format": "rowchunks"})
                        if k.endswith("meta") else "part")
    monkeypatch.setattr(main, "_generic_mirror_decode", lambda m, p: [dict(r, status="open", id=1)])
    assert main._generic_hydrate_table(db, "fno_fut_paper_trades")
    assert _status(db, "fno_fut_paper_trades") == ["closed"]


def test_export_waits_for_both_restores_and_hides_order_ids(db, monkeypatch):
    t = "real_closed_trades"
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "u")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "k")
    main._paper_archive_merge(db, t, [dict(BASE[t], entry_order_id="123", **DONE[t]),
                                      dict(BASE[t], opened_at=7.0, status="pending")])
    for s in (main._git_tier_hydrated, main._generic_mirror_hydrated):
        with pytest.raises(HTTPException):
            main.paper_archive_export(t)
        s.add(t)
    out = main.paper_archive_export(t)
    assert out["count"] == 1 and "entry_order_id" not in out["rows"][0]
    with pytest.raises(HTTPException):
        main.paper_archive_export("real_positions")


def test_small_state_tables_keep_writing_while_paused():
    for t in ("positions", "trades", "news_trades", "real_closed_trades", "pending_open_triggers", "pending_limit_entries"):
        assert t in main._GENERIC_MIRROR_TABLES and main._upstash_pause_exempt(f"tv_paper_bot:tbl:{t}:v1:r0")
    assert not main._upstash_pause_exempt("tv_paper_bot:tbl:fno_momo_paper_trades:v1:r0")
