"""B-1925: the ATM-leg and index premium samples survive a restart (Upstash mirror), so ATM-chain View 6 variants
do not sit 15 min in skipped_momentum_warming_up after every boot."""
import main


def _reset(monkeypatch, store):
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "https://x")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "t")
    monkeypatch.setattr(main, "_upstash_get", lambda k: store.get(k))
    monkeypatch.setattr(main, "_upstash_set", lambda k, v: store.__setitem__(k, v))
    # B-1926: fresh dicts via monkeypatch, so these samples never leak into later tests (order-dependent failures)
    monkeypatch.setattr(main, "_FNO_ATMC_HIST", {})
    monkeypatch.setattr(main, "_FNO_IDX_HIST", {})
    monkeypatch.setattr(main, "_FNO_ATMC_CACHE", {"ts": 0.0, "chains": {}})
    monkeypatch.setattr(main, "_FNO_ATMC_HIST_SYNC", {"restored": False, "last_save_ts": 0.0, "error": None, "loaded": 0})


def test_save_then_restore_after_wipe(monkeypatch):
    store = {}
    _reset(monkeypatch, store)
    now = 1_800_000_000.0
    leg = "NIFTY 26000 CE 08-Dec-2026"
    chains = {"NIFTY": ([{"contract": leg, "lastPrice": 40.0}], 26000)}
    for i in range(17):  # one tape sample a minute for 16 min
        main._FNO_IDX_HIST.setdefault("NIFTY", []).append((now + i * 60, 26000.0 + i))
        chains["NIFTY"][0][0]["lastPrice"] = 40.0 + i
        main._fno_atmc_note(chains, now + i * 60)
    assert main.FNO_ATMC_HIST_UPSTASH_KEY in store
    main._fno_atmc_hist_save(now + 16 * 60 + main.FNO_ATMC_HIST_SAVE_S)  # final save
    saved_n = len(main._FNO_ATMC_HIST[leg])
    # restart: memory wiped
    main._FNO_ATMC_HIST.clear()
    main._FNO_IDX_HIST.clear()
    main._FNO_ATMC_HIST_SYNC.update(restored=False, last_save_ts=0.0)
    t_boot = now + 16 * 60 + 150
    assert main._fno_atmc_hist_restore(t_boot) == 2
    h = main._FNO_ATMC_HIST[leg]
    assert len(h) == saved_n and h[0][1] == 40.0
    chg15, _ = main._fno_chg_window(main._FNO_ATMC_HIST, leg, 60.0, now + 15 * 60 + 30,
                                    main.FNO_CHG_WINDOW_S, main.FNO_CHG_MAX_BASE_AGE_S)
    assert chg15 == 50.0  # 40 -> 60: the 15-min base is back right after the boot
    assert main._FNO_IDX_HIST["NIFTY"][0][1] == 26000.0


def test_never_overwrites_before_restore(monkeypatch):
    store = {main.FNO_ATMC_HIST_UPSTASH_KEY: "keep"}
    _reset(monkeypatch, store)
    assert main._fno_atmc_hist_save(1_800_000_000.0) is False
    assert store[main.FNO_ATMC_HIST_UPSTASH_KEY] == "keep"


def test_bad_payload_never_raises(monkeypatch):
    store = {main.FNO_ATMC_HIST_UPSTASH_KEY: "{not json"}
    _reset(monkeypatch, store)
    assert main._fno_atmc_hist_restore(1_800_000_000.0) == 0
    assert main._FNO_ATMC_HIST_SYNC["restored"] is True
