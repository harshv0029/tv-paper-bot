"""B-2333: the paper cost book and the View 6 mirror only redo what changed, with the same result as the full work."""
import json
import random
import time

import pytest

import main


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(main, "_ORB_BOOK", {})
    monkeypatch.setattr(main, "_generic_mirror_sums_state", {})
    main.init_db()
    c = main.get_db()
    yield c
    c.close()


def _full(c):
    """The replay as it was before B-2333."""
    book, out = {}, []
    for t in c.execute("SELECT * FROM trades WHERE strategy LIKE ? ORDER BY id", (main.ORB_STRATEGY_PREFIX + "%",)):
        px, b = t["price"] * t["fx_to_inr"], book.setdefault(t["symbol"], {"qty": 0.0, "avg": 0.0})
        if t["action"] == "buy":
            q = b["qty"] + t["qty"]
            b["avg"] = ((b["qty"] * b["avg"]) + (t["qty"] * px)) / q if q else 0.0
            b["qty"] = q
        else:
            out.append((t["symbol"], t["ts"], (px - b["avg"]) * min(t["qty"], b["qty"])))
            b["qty"] -= t["qty"]
    return out


def _trade(c, r, strat=None):
    c.execute("INSERT INTO trades (ts, symbol, action, qty, price, fx_to_inr, strategy, raw_payload) VALUES (?,?,?,?,?,?,?,'{}')",
              (r.random() * 1e9, r.choice("ABC"), r.choice(["buy", "sell"]), r.randint(1, 9), r.uniform(50, 500), r.choice([1.0, 84.5]),
               strat or main.ORB_STRATEGY_PREFIX + "x"))


def test_book_equals_the_full_replay_through_adds_edits_and_deletes(db):
    r = random.Random(7)
    assert main._orb_sells(db) == []
    for step in range(60):
        for _ in range(r.randint(0, 4)):
            _trade(db, r)
        _trade(db, r, "swing-other")
        if step == 20:
            db.execute("DELETE FROM trades WHERE id = 5")
        if step == 30:
            db.execute("UPDATE trades SET price = price + 1 WHERE id = (SELECT MIN(id) FROM trades WHERE strategy LIKE 'orb-%')")
        db.commit()
        assert main._orb_sells(db) == _full(db) != None  # noqa: E711


def test_only_new_rows_are_replayed(db):
    r = random.Random(1)
    for _ in range(50):
        _trade(db, r)
    db.commit()
    main._orb_sells(db)
    seen = []
    db.set_trace_callback(seen.append)
    main._orb_sells(db)
    assert any("id > 50" in q for q in seen) and not any("id > -1" in q for q in seen)


def _paper(c, i, status="closed"):
    c.execute("INSERT INTO fno_momo_paper_trades (tag, day, status, contract, underlying, option_type, opened_ts, entry_price, peak_price, "
              "stop_price, last_price, last_ts, price_path) VALUES ('t', '2027-01-01', ?, 'c', 'NIFTY', 'PE', ?, 10, 11, 9, 10, ?, '[[1,2]]')",
              (status, i, i))


def _old(c):
    return main._generic_mirror_row_chunks([dict(r) for r in c.execute("SELECT * FROM fno_momo_paper_trades ORDER BY rowid")])


def test_mirror_sends_exactly_the_chunks_that_changed(db):
    T = "fno_momo_paper_trades"
    for i in range(450):
        _paper(db, i, "open" if i in (120, 449) else "closed")
    db.commit()
    import hashlib
    sha = lambda x: hashlib.sha256(x.encode()).hexdigest()  # noqa: E731
    remote = {}

    def go(force=False):
        n, texts, hashes, digest = main._generic_mirror_build_by_sums(db, T, force)
        remote.update(texts)
        want = _old(db)
        assert hashes == [sha(x) for x in want] and [remote[i] for i in range(len(want))] == want
        assert n == db.execute(f"SELECT COUNT(*) FROM {T}").fetchone()[0]
        return sorted(texts), digest
    first = go()
    assert first[0] == [0, 1, 2, 3, 4]
    assert go() == ([], first[1])
    db.execute(f"UPDATE {T} SET last_price = 12, peak_price = 12, last_ts = 999 WHERE status = 'open' AND opened_ts = 120")
    db.commit()
    assert go()[0] == [1]
    _paper(db, 451, "open")
    db.commit()
    assert go()[0] == [4]
    db.execute(f"UPDATE {T} SET status = 'closed', close_ts = 5, close_price = 9, net_pct = -10 WHERE opened_ts = 451")
    db.commit()
    assert go()[0] == [4]
    db.execute(f"DELETE FROM {T} WHERE opened_ts = 250")  # every later row moves up one place
    db.commit()
    assert go()[0] == [2, 3, 4]
    assert go(force=True)[0] == [0, 1, 2, 3, 4]


def test_a_change_the_sums_miss_is_found_by_the_regular_full_pass(db):
    for i in range(150):
        _paper(db, i)
    db.commit()
    main._generic_mirror_build_by_sums(db, "fno_momo_paper_trades")
    db.execute("UPDATE fno_momo_paper_trades SET open_reason = 'x' WHERE opened_ts = 3")
    db.commit()
    sent = [sorted(main._generic_mirror_build_by_sums(db, "fno_momo_paper_trades")[1]) for _ in range(main._GENERIC_MIRROR_FULL_EVERY + 1)]
    assert sent[0] == [] and sent[-1] == [0, 1]


def test_push_pass_uses_it_and_skips_when_nothing_changed(db, monkeypatch):
    T, put = "fno_momo_paper_trades", {}
    for i in range(250):
        _paper(db, i)
    db.commit()
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "u")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "t")
    monkeypatch.setattr(main, "_generic_mirror_hydrated", {T})
    monkeypatch.setattr(main, "_generic_mirror_last_hash", {})
    monkeypatch.setattr(main, "_upstash_set", lambda k, v: put.__setitem__(k, v))
    assert main.sync_generic_tables_external(only=(T,)) == 1 and len(put) == 4
    got = [json.loads(put[main._generic_mirror_key(T, f"r{i}")]) for i in range(3)]
    assert sum(map(len, got)) == 250 and json.loads(put[main._generic_mirror_key(T, "meta")])["rows"] == 250
    put.clear()
    assert main.sync_generic_tables_external(only=(T,)) == 0 and put == {}
    db.execute(f"UPDATE {T} SET last_ts = ? WHERE opened_ts = 110", (time.time(),))
    db.commit()
    assert main.sync_generic_tables_external(only=(T,)) == 1 and len(put) == 2
