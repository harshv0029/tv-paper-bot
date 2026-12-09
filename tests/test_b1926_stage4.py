"""B-1926 (user 2026-12-08): stage-4 PAPER permutations in Views 5, 6 and 7, plus the View 6 duplicate-row cleanup."""
import fno_multileg as ml
import main


def _row(c, tag, ts, contract, status="closed", close_ts=None, last_ts=1.0):
    c.execute("INSERT INTO fno_momo_paper_trades (tag, day, status, contract, underlying, option_type, opened_ts, "
              "entry_price, peak_price, stop_price, last_ts, close_ts) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
              (tag, "2026-12-02", status, contract, "NIFTY", "CE", ts, 100.0, 110.0, 98.0, last_ts, close_ts))


def test_dedupe_keeps_one_most_advanced_row(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "d.db"))
    main.init_db()
    with main.closing(main.get_db()) as c:
        _row(c, "a", 1.0001, "X", "open", None, 5.0)       # id 1: stale open copy
        _row(c, "a", 1.0001, "X", "closed", 9.0, 9.0)      # id 2: the closed copy wins
        _row(c, "a", 1.0001, "X", "closed", 9.0, 9.0)      # id 3: exact duplicate
        _row(c, "b", 2.0, "Y")                             # unique
        c.commit()
        assert main._momo_paper_dedupe(c) == 2
        got = [dict(r) for r in c.execute("SELECT id, tag, status FROM fno_momo_paper_trades ORDER BY id")]
        assert got == [{"id": 2, "tag": "a", "status": "closed"}, {"id": 4, "tag": "b", "status": "closed"}]
        assert main._momo_paper_dedupe(c) == 0  # idempotent


def test_hydrate_dedupes_restored_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "h.db"))
    main.init_db()
    rows = [{"id": i, "tag": "a", "day": "2026-12-02", "status": "closed", "contract": "X", "underlying": "NIFTY",
             "option_type": "CE", "opened_ts": 5.0, "entry_price": 1.0, "peak_price": 1.0, "stop_price": 0.9}
            for i in (1, 773, 1653)]
    meta = {"chunks": 1}
    monkeypatch.setattr(main, "_upstash_get", lambda k: main.json.dumps(meta) if k.endswith("meta") else "x")
    monkeypatch.setattr(main, "_generic_mirror_decode", lambda m, parts: rows)
    with main.closing(main.get_db()) as c:
        assert main._generic_hydrate_table(c, "fno_momo_paper_trades") is True
        assert c.execute("SELECT COUNT(*) FROM fno_momo_paper_trades").fetchone()[0] == 1


def test_v6_stage4_grid_paper_only_and_unique():
    g = main.FNO_MOMO_B1926_GRID
    assert len(g) == 15 and all(v in main.FNO_MOMO_VARIANTS for v in g)
    tags = [v["tag"] for v in main.FNO_MOMO_ALL_VARIANTS]
    assert len(tags) == len(set(tags))
    assert all("_c4_" in v["tag"] and main._fno_v6_parked(v["tag"]) and v["tag"] in main.FNO_V6_PARKED_TAGS for v in g)
    assert all(v.get("hold_any_gate") and v["max_hold_s"] in (900, 1800, 2700) for v in g)
    by = {v["tag"]: v for v in g}
    s = by["fno_atm10top5_momo__mom5m15m_idxdir_delta_ivatm_lev40_c4_idxstrong__long_opt__5m__trail2_tgt20_hold30__v1"]
    assert s["target"] == 0.20 and s["trail"] == 0.02 and s["gate"] == main.FNO_ATMC_GATE and s.get("min_leverage")


def test_c4_skip_filters_the_chosen_candidate():
    by = {v["tag"]: v for v in main.FNO_MOMO_B1926_GRID}
    idx = next(v for t, v in by.items() if "_c4_idxstrong" in t)
    assert main._fno_c4_skip(idx, {}, 0.31, "NIFTY") is None
    assert main._fno_c4_skip(idx, {}, -0.45, "SENSEX") is None  # a strong DOWN day counts too (PE legs)
    assert main._fno_c4_skip(idx, {}, 0.12, "NIFTY") == "skipped_c4_index_move_small"
    assert main._fno_c4_skip(idx, {}, None, "NIFTY") == "skipped_c4_index_move_small"
    nif = next(v for t, v in by.items() if "_c4_niftypost" in t)
    assert main._fno_c4_skip(nif, {}, 0.0, "BANKNIFTY") == "skipped_c4_index"
    c15 = next(v for t, v in by.items() if "_c4_chg15ge3" in t)
    assert main._fno_c4_skip(c15, {"chg15_pct": 3.2}, 0.0, "NIFTY") is None
    assert main._fno_c4_skip(c15, {"chg15_pct": 2.9}, 0.0, "NIFTY") == "skipped_c4_chg15_small"
    oi = next(v for t, v in by.items() if "_c4_oibuild" in t)
    assert main._fno_c4_skip(oi, {"oi_build": "short_buildup"}, 0.0, "NIFTY") == "skipped_c4_oi_build"
    assert main._fno_c4_skip(oi, {"oi_build": "short_covering"}, 0.0, "NIFTY") is None
    assert main._fno_c4_skip(main.FNO_MOMO_VARIANTS[0], {}, None, "BANKNIFTY") is None  # earlier variants unchanged


def test_v7_stage4_spreads_drop_the_tight_trail():
    c4 = [v for v in ml.VARIANTS if "_c4_" in v["tag"]]
    assert len(c4) == 8
    v6 = {v["tag"] for v in main.FNO_MOMO_ALL_VARIANTS}
    assert all(v["parent"] in v6 and v["structure"] == "dspread" for v in c4)
    assert {v["exit"] for v in c4} == {"tgt20_hold30", "trail8_hold90"}
    tg = next(v for v in c4 if v["exit"] == "tgt20_hold30")
    assert ml.exit_reason(tg, 10.0, 12.0, 12.0, 0.0, 60.0, 600) == "target"
    assert ml.exit_reason(tg, 10.0, 9.0, 12.0, 0.0, 60.0, 600) is None  # no trail: a dip does not exit


def test_v5_solo_variants_open_on_one_trusted_publisher(tmp_path, monkeypatch):
    solo = [v for v in main.NEWS_VARIANTS if v["filter"] == "solo"]
    assert len(solo) == 6 and len({v["tag"] for v in main.NEWS_VARIANTS}) == len(main.NEWS_VARIANTS)
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "n.db"))
    main.init_db()
    stock = {"score": 0.6, "hard_pos": [("order win", "X wins order", "moneycontrol")], "hard_neg": []}
    with main.closing(main.get_db()) as c:
        main._news_variants_step(c, "X.NS", stock, 1_800_000_000.0, 100.0)
        tags = {r[0] for r in c.execute("SELECT tag FROM news_paper_variants")}
    assert tags == {v["tag"] for v in solo if v["direction"] == "long"}  # the 2-publisher grid stays shut


def test_stage4_tags_registered():
    import strategy_registry as sr
    names = {s.name for s in sr.REGISTRY}
    tags = [v["tag"] for v in main.FNO_MOMO_B1926_GRID] + [v["tag"] for v in main.NEWS_VARIANTS if v["filter"] == "solo"]
    tags += [v["tag"] for v in ml.VARIANTS if "_c4_" in v["tag"]]
    assert all(t in names for t in tags)
