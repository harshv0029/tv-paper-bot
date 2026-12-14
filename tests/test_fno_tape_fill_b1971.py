"""B-1971: /fno-tape?fill=1 reads Upstash in MGET chunks (not 376 GETs), skips not-yet-reached minutes today and
skips entirely while Upstash sleeps. No network."""
import datetime as dt
import os
import tempfile

import pytest

import main


@pytest.fixture
def env(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "https://fake")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "tok")
    monkeypatch.setattr(main, "_upstash_offhours_zero", lambda *a, **k: False)
    calls = []

    def mget(keys):
        calls.append(list(keys))
        return [None] * len(keys)
    monkeypatch.setattr(main, "_upstash_mget", mget)
    monkeypatch.setattr(main, "_upstash_get", lambda k: pytest.fail("per-minute GET must not be used"))
    yield calls
    os.remove(path)


def test_past_day_fill_uses_mget_chunks(env, monkeypatch):
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 11, 12, 0))
    out = main._fno_tape_export("2026-12-10", fill=True)
    n = len(main._fno_tape_minutes("2026-12-10"))
    assert n == 376 and sum(len(c) for c in env) == n
    assert len(env) == 4 and max(len(c) for c in env) <= main.FNO_TAPE_FILL_CHUNK
    assert out["minutes"] == 0 and out["fill_error"] is None


def test_today_skips_future_minutes(env, monkeypatch):
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 11, 9, 8))
    out = main._fno_tape_export("2026-12-11", fill=True)
    assert env == [] and out["filled_from_upstash"] == 0  # 09:08 IST: no minute reached yet, zero Upstash calls
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 11, 9, 20))
    main._fno_tape_export("2026-12-11", fill=True)
    assert env[-1][-1].endswith(":0920") and sum(len(c) for c in env) == 6


def test_offhours_skips_fill(env, monkeypatch):
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 11, 20, 0))
    monkeypatch.setattr(main, "_upstash_offhours_zero", lambda *a, **k: True)
    out = main._fno_tape_export("2026-12-10", fill=True)
    assert env == [] and "offhours" in out["fill_error"]


def test_mget_error_reported_not_raised(env, monkeypatch):
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 11, 12, 0))
    monkeypatch.setattr(main, "_upstash_mget", lambda ks: (_ for _ in ()).throw(RuntimeError("down")))
    out = main._fno_tape_export("2026-12-10", fill=True)
    assert out["fill_error"] == "down" and out["minutes"] == 0


def test_upstash_mget_unmasks_in_order(monkeypatch):
    class R:
        content = b"x"

        def raise_for_status(self):
            pass

        def json(self):
            return {"result": ["a", None, "c"]}
    sent = {}
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "https://fake")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "tok")
    monkeypatch.setattr(main.requests, "post", lambda url, **k: sent.update(k) or R())
    monkeypatch.setattr(main, "_upstash_meter", lambda *a, **k: None)
    monkeypatch.setattr(main, "_upstash_unmask", lambda k, v: v)
    assert main._upstash_mget(["k1", "k2", "k3"]) == ["a", None, "c"]
    assert sent["json"] == ["MGET", "k1", "k2", "k3"]
    assert main._upstash_mget([]) == []
