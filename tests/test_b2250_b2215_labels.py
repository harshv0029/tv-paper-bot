"""B-2250: a share exit is not a short entry in the remark log. B-2215: /entry-funnel counts the commodity engine's signals.
Run: pytest tests/test_b2250_b2215_labels.py"""
import time

import main


def test_an_exit_sale_is_not_logged_as_a_short_entry(monkeypatch):
    got = []
    monkeypatch.setattr(main, "_remark", lambda *a, **k: got.append((a[0], a[2])))
    main._remark_attempt("TATACONSUM.NS", "S", "confirmed", None, None, None)  # share exit: no strategy on the row
    main._remark_attempt("X.NS", "S", "failed", None, None, None)
    assert got == []
    main._remark_attempt("X.NS", "S", "confirmed", None, "tag_short", None)
    main._remark_attempt("X.NS", "S", "skipped_no_live_tick", None, None, None)
    assert got == [("tag_short", "real_order_placed"), (None, "skipped_no_live_tick")]


def test_commodity_signals_are_counted(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "f.db"))
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "")
    main.init_db()
    ins = f"INSERT INTO {main._MCX_IP_TABLE} (tag, symbol, direction, tf, status, sig_bar_ts, opened_ts, entry_px) VALUES (?,?,?,?,?,?,?,100)"
    before = main.entry_funnel()["categories"]["commodity"]["paper_entries_today"]
    with main.closing(main.get_db()) as c:
        c.execute(ins, ("a__b__long__1h__x__v1", "NG=F", "long", "1h", "open", "s1", time.time()))
        c.execute(ins, ("a__b__long__4h__x__v1", "NG=F", "long", "4h", "open", "s2", time.time() - 3 * 86400))
        c.commit()
    d = main.entry_funnel()["categories"]["commodity"]
    assert d["paper_entries_today"] == before + 1 and d["strategies_fired"] == 1
    assert "no setup fired" not in d["verdict"]
    w = main._entry_funnel_window(time.time() - 86400, {}, {"commodity": ["x"]})["categories"]["commodity"]  # the 24-hour block too
    assert w["paper_entries"] == 1 and "no setup fired" not in w["verdict"]
