"""B-2178: the git tables are downloaded side by side at startup, still written one at a time and in the same order."""
import gzip
import io
import json
import threading

import pytest

import main


class _Resp:
    def __init__(self, rows, status=200, zipped=True):
        body = json.dumps({"rows": rows}).encode()
        self.status_code, self.headers = status, {"Content-Encoding": "gzip"} if zipped else {}
        data = gzip.compress(body) if zipped else body

        class _Raw(io.BytesIO):
            def read(self, n=-1, decode_content=None):
                assert decode_content is False  # held compressed until its turn
                return super().read(n)
        self.raw = _Raw(data)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def close(self):
        pass


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "p.db"))
    main.init_db()
    monkeypatch.setattr(main, "_git_tier_hydrated", set())
    monkeypatch.setattr(main, "_git_tier_unhydrated_since", {})
    monkeypatch.setattr(main, "_GENERIC_MIRROR_GIT_TIER", ("signal_shadow_log", "real_order_events", "short_trades_closed"))


def _name(url):
    return ("side:" if "/state-sync/" in url else "") + url.rsplit("/", 1)[1][:-5]


EV = {"id": 1, "ts": 1.0, "symbol": "A", "leg": "sl", "event": "placed", "order_id": "o1"}


def test_downloads_overlap_and_writes_keep_their_order(db, monkeypatch):
    four, wrote = threading.Barrier(4), []
    real = main._generic_mirror_table_columns
    monkeypatch.setattr(main, "_generic_mirror_table_columns", lambda c, t: wrote.append((t, threading.get_ident())) or real(c, t))

    def get(url, **k):
        four.wait(5)  # breaks unless the 3 files + 1 side copy are in flight together
        return _Resp([EV] if "real_order" in url else [], zipped="side:" not in _name(url))
    monkeypatch.setattr(main.requests, "get", get)
    assert main.hydrate_git_tier_tables() == 3
    assert [t for t, _ in wrote] == list(main._GENERIC_MIRROR_GIT_TIER) and len({i for _, i in wrote}) == 1
    with main.closing(main.get_db()) as c:
        assert c.execute("SELECT COUNT(*) FROM real_order_events").fetchone()[0] == 1


def test_one_failed_or_cut_download_only_delays_its_own_table(db, monkeypatch):
    def get(url, **k):
        n = _name(url)
        if n == "signal_shadow_log":
            raise main.requests.exceptions.ConnectionError("down")
        r = _Resp([EV] if n == "real_order_events" else [])
        if n == "short_trades_closed":
            r.raw = type(r.raw)(r.raw.getvalue()[:-9])  # cut short
        return r
    monkeypatch.setattr(main.requests, "get", get)
    main.hydrate_git_tier_tables()
    assert main._git_tier_hydrated == {"real_order_events"}
    assert set(main._git_tier_unhydrated_since) == {"signal_shadow_log", "short_trades_closed"}
    monkeypatch.setattr(main.requests, "get", lambda url, **k: _Resp([]))
    assert main.hydrate_git_tier_tables() == 3 and not main._git_tier_unhydrated_since


def test_a_failed_side_copy_still_restores_the_main_copy(db, monkeypatch):
    def get(url, **k):
        if "side:" in _name(url):
            raise main.requests.exceptions.ConnectionError("down")
        return _Resp([EV] if "real_order" in url else [])
    monkeypatch.setattr(main.requests, "get", get)
    main.hydrate_git_tier_tables()
    assert "real_order_events" in main._git_tier_hydrated


def test_a_table_with_rows_is_not_downloaded_and_nothing_to_do_downloads_nothing(db, monkeypatch):
    with main.closing(main.get_db()) as c:
        c.execute("INSERT INTO real_order_events (ts, symbol, leg, event) VALUES (2, 'B', 'sl', 'x')")
        c.execute("INSERT INTO signal_shadow_log (ts, day, taken) VALUES (1, 'd', 1)")
        c.commit()
    asked = []
    monkeypatch.setattr(main.requests, "get", lambda url, **k: asked.append(_name(url)) or _Resp([]))
    main.hydrate_git_tier_tables()
    assert sorted(asked) == ["real_order_events", "short_trades_closed", "side:real_order_events"]
    main.hydrate_git_tier_tables()
    assert len(asked) == 3
