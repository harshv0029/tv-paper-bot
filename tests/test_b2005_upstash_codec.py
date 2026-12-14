"""B-2005: the viable stack key and fo option candle chunks are stored compressed; plain values still read."""
import json
import sqlite3

import fo_candle_journal as fj
import upstash_codec as uc


def test_pack_roundtrip_and_plain_passthrough():
    big = json.dumps([[i, "NIFTY25DEC24000CE", 101.5, 102.25, i * 3] for i in range(3000)])
    packed = uc.pack(big)
    assert packed.startswith("z1:") and len(packed) < len(big) / 3
    assert uc.unpack(packed) == big
    assert uc.unpack(big) == big            # pre-B-2005 plain JSON
    assert uc.pack("[1,2]") == "[1,2]"      # small values stay plain
    assert uc.unpack(None) is None


def _db(rows):
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE fo_option_candles (id INTEGER PRIMARY KEY AUTOINCREMENT, instrument_token TEXT, "
              "kotak_trading_symbol TEXT, underlying TEXT, kind TEXT, right TEXT, strike REAL, expiry TEXT, "
              "bucket_start_ts REAL, open REAL, high REAL, low REAL, close REAL, tick_count INTEGER, "
              "UNIQUE(instrument_token, bucket_start_ts))")
    for r in rows:
        c.execute(f"INSERT INTO fo_option_candles ({','.join(fj.COLUMNS)}) VALUES ({','.join('?' * 13)})", r)
    c.commit()
    return c


def test_candle_chunks_written_compressed_and_restored():
    fj._last_hash.clear(); fj._last_fp.clear(); fj._last_push_ts.clear()
    day_ts = 1797220000.0  # 2026-12-14 IST
    rows = [(f"t{i % 50}", f"SYM{i % 50}", "NIFTY", "opt", "CE", 24000.0, "2026-12-30",
             day_ts + 60 * (i // 50), 100.0, 101.0, 99.0, 100.5, 3) for i in range(2500)]
    store = {}
    n = fj.sync_to_remote(_db(rows), store.get, store.__setitem__, now=day_ts + 86400 * 2)
    assert n == 1
    chunks = [v for k, v in store.items() if ":r" in k]
    assert chunks and all(v.startswith("z1:") for v in chunks)
    fj._last_hash.clear(); fj._last_fp.clear()
    dst = _db([])
    assert fj.restore_from_remote(dst, store.get) == 2500
    day = fj.ist_day(day_ts)
    assert fj.export_day_page(store.get, day)["rows"][0]["kotak_trading_symbol"] == "SYM0"
    # restored hashes are on the raw JSON, so an unchanged re-sync writes nothing
    writes = []
    fj.sync_to_remote(dst, store.get, lambda k, v: writes.append(k), now=day_ts + 86400 * 2)
    assert not [k for k in writes if ":r" in k]


def test_plain_legacy_chunks_still_restore():
    fj._last_hash.clear(); fj._last_fp.clear()
    day = "2026-12-11"
    row = ["t1", "S", "NIFTY", "opt", "CE", 1.0, "2026-12-30", 1796960000.0, 1, 2, 0.5, 1.5, 2]
    store = {f"{fj.PREFIX}:days": json.dumps([day]),
             fj._key(day, "meta"): json.dumps({"format": "rowchunks", "chunks": 1, "rows": 1}),
             fj._key(day, "r0"): json.dumps([row])}
    assert fj.restore_from_remote(_db([]), store.get) == 1


def test_viable_stack_key_packed_and_decoded(monkeypatch):
    import main
    store = {}
    monkeypatch.setattr(main, "_upstash_get", lambda k: store.get(k))
    monkeypatch.setattr(main, "_upstash_set", lambda k, v: store.__setitem__(k, v))
    main._VIABLE_STACK_RAW_CACHE.update(raw=None, ts=0.0)
    payload = json.dumps([{"created_at": 1.0 + i, "label": f"L{i}", "names": ["x" * 40] * 20} for i in range(20)])
    store[main._VIABLE_STACK_REDIS_KEY] = uc.pack(payload)
    assert store[main._VIABLE_STACK_REDIS_KEY].startswith("z1:")
    assert main._viable_stack_remote_raw() == payload
    main._VIABLE_STACK_RAW_CACHE.update(raw=None, ts=0.0)
    store[main._VIABLE_STACK_REDIS_KEY] = payload  # legacy plain value
    assert main._viable_stack_remote_raw() == payload
    main._VIABLE_STACK_RAW_CACHE.update(raw=None, ts=0.0)
