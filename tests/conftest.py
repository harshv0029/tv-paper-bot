import os
import pytest

# B-2015 (user yes 2026-12-15): scripts/suite.sh runs pytest -n auto, and every xdist worker used to share one
# ./paper_trades.db, so one worker's stack/state rows leaked into another worker's test mid-run (21 == 1 in
# test_git_file_restores_empty_stack; a foreign viable-stack row in the options leaderboard). Each test process now
# gets its own DB file, set before main is imported (main reads DB_PATH at import). An explicit DB_PATH is kept.
# When test files are named on the command line, the xdist controller loads this file first and its workers inherit its
# DB_PATH, so they all shared one DB again. TVPB_TEST_DB marks a path set here (not by the user): each process replaces it.
if not os.environ.get("DB_PATH") or os.environ.get("DB_PATH") == os.environ.get("TVPB_TEST_DB"):
    import atexit as _atexit
    import tempfile as _tempfile
    _B2015_DB = os.path.join(_tempfile.gettempdir(),
                             f"tvpb_test_{os.environ.get('PYTEST_XDIST_WORKER', 'main')}_{os.getpid()}.db")
    os.environ["DB_PATH"] = _B2015_DB
    os.environ["TVPB_TEST_DB"] = _B2015_DB

    def _b2015_drop_db(path=_B2015_DB):
        for suffix in ("", "-wal", "-shm", "-journal"):
            try:
                os.remove(path + suffix)
            except OSError:
                pass
    _atexit.register(_b2015_drop_db)


@pytest.fixture(autouse=True)
def _swing_entry_cutoff_off_by_default(monkeypatch):
    # The 15:00 IST real swing entry cutoff is wall-clock dependent; tests that
    # exercise it set it explicitly. Everything else must not depend on when it runs.
    import main
    monkeypatch.setattr(main, "SWING_REAL_ENTRY_CUTOFF_MIN", 24 * 60 + 1)


import pytest as _pytest_viab


@_pytest_viab.fixture(autouse=True)
def _reset_viable_stack_state():
    """The explorer viable stack is process-global state (strategy_registry.VIABLE_OVERRIDES/VIABLE_STACK_ACTIVE,
    reloaded from the DB by main._load_viable_overrides); never let one test's stack leak into another."""
    import sys as _sys
    _m = _sys.modules.get("main")
    _db_path = getattr(_m, "DB_PATH", None)
    try:
        import strategy_registry as _sr
        _sr.VIABLE_OVERRIDES.clear()
        _sr.VIABLE_STACK_ACTIVE = False
    except Exception:
        pass
    try:
        if _m is not None:
            _m._SCAN_ACTIVITY_CACHE.clear()  # B-1276 30s cache must not leak across tests
    except Exception:
        pass
    try:
        if _m is not None:  # B-1394 last-good /real-open-positions copy must not leak across tests
            _m._real_open_positions_last_good.update(payload=None, as_of=None)
            _m._real_open_positions_build_state["fut"] = None
    except Exception:
        pass
    yield
    if _m is not None and _db_path is not None:
        _m.DB_PATH = _db_path  # a test that swaps in a temp DB (stack rows) must not leak it


@pytest.fixture(autouse=True)
def _no_live_viable_stack_restore(request, monkeypatch):
    """B-1325: the stack restore pulls the owner's LIVE explorer stack (Upstash, then git) into the test DB, after
    which every viability test follows whatever stack was last saved. Only the restore's own tests may reach out."""
    if request.node.fspath.basename in ("test_viable_stack_never_empty.py", "test_b1379_pileup_and_sl_lock.py"):
        return
    import main
    monkeypatch.setattr(main, "_ensure_viable_stack_hydrated", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _scan_gate_ignores_todays_calendar(monkeypatch):
    """_run_swing_scan / _scheduler_tick skip on NSE holidays and weekends.
    Tests that exercise them must not depend on the day the suite runs, so
    the no-argument ("today") form is pinned open. Explicit-date calls (the
    calendar tests) still hit the real function."""
    try:
        import main
    except Exception:
        return
    real = main.is_nse_trading_day
    monkeypatch.setattr(
        main, "is_nse_trading_day",
        lambda date=None: True if date is None else real(date))


@pytest.fixture(autouse=True)
def _option_pool_open_except_its_own_tests(request, monkeypatch):
    """B-1314's option-pool gate rejects the placeholder tags many option-mechanics tests use; those tests exercise
    SL/sizing, not the pool, so the gate is opened for them. tests/test_option_pool_gate.py tests the real gate."""
    if request.node.module.__name__.endswith(("test_option_pool_gate", "test_b1951_single_leg_direction_same_day")):
        return
    try:
        import main
    except Exception:
        return
    monkeypatch.setattr(main, "_option_pool_allows", lambda tag, *_a, **_k: True)


@pytest.fixture(autouse=True)
def _option_spread_unread_by_default(request, monkeypatch):
    """B-1328: _real_fo_buy_contract reads the live bid/ask; tests must never reach Kotak. Unread = no gate."""
    if request.node.fspath.basename == "test_option_spread_gate.py":
        return
    try:
        import nse_fo_chain
    except Exception:
        return
    monkeypatch.setattr(nse_fo_chain, "fetch_option_liquidity",
                        lambda c: {"bid": None, "ask": None, "open_interest": None, "volume": None})


@pytest.fixture(autouse=True)
def _registry_gate_without_stack_in_tests(request, monkeypatch):
    """2026-10-21: live real entry needs the explorer stack. Most gate tests check the registry PFnet path with no stack
    saved, so they run with the old fallback; test_real_entry_needs_explorer_stack.py checks the live rule itself."""
    if request.node.fspath.basename == "test_real_entry_needs_explorer_stack.py":
        return
    try:
        import main
    except Exception:
        return
    # a test that re-imports main leaves older test modules holding the previous module object: patch both
    for _m in {id(main): main, id(getattr(request.module, "main", main)): getattr(request.module, "main", main)}.values():
        if hasattr(_m, "REAL_ENTRY_REQUIRES_EXPLORER_STACK"):
            monkeypatch.setattr(_m, "REAL_ENTRY_REQUIRES_EXPLORER_STACK", False)


@pytest.fixture(autouse=True)
def _clear_fo_rows_cache():
    """B-1362: nse_fo_chain caches search_scrip rows; tests patch search_scrip with different data, so start empty."""
    import nse_fo_chain
    nse_fo_chain._fo_rows_cache.clear()


@pytest.fixture(autouse=True)
def _swing_session_open_in_tests(request, monkeypatch):
    """B-1373: real swing entries are blocked outside NSE hours; existing swing tests assume an open session, so stub it
    open (test_swing_entry_market_closed.py checks the closed case itself)."""
    if request.node.fspath.basename == "test_swing_entry_market_closed.py":
        return
    try:
        import main
    except Exception:
        return
    for _m in {id(main): main, id(getattr(request.module, "main", main)): getattr(request.module, "main", main)}.values():
        if hasattr(_m, "_swing_real_entry_session_open"):
            monkeypatch.setattr(_m, "_swing_real_entry_session_open", lambda: True)


@pytest.fixture(autouse=True)
def _single_leg_same_day_off_in_tests(request, monkeypatch):
    """B-1951: single-leg options exit the same day and take no buy after the cutoff. Existing tests use fixed dates and
    run at any wall-clock time, so stub both off (tests/test_b1951_*.py check the real rule)."""
    if request.node.fspath.basename.startswith("test_b1951"):
        return
    try:
        import main
    except Exception:
        return
    if hasattr(main, "_single_leg_must_exit_today"):
        monkeypatch.setattr(main, "_single_leg_must_exit_today", lambda row, now=None: False)
        monkeypatch.setattr(main, "_single_leg_entry_closed", lambda segment, now=None: False)


@pytest.fixture(autouse=True)
def _reset_recent_sl_placed():
    """B-1379: kotak_real_orders remembers SLs it placed in the last few seconds; never carry that between tests."""
    import kotak_real_orders as _kro
    _kro._RECENT_SL_PLACED.clear()
    _kro._BAND_REF_CACHE.clear()
    _kro._ORDER_REASONS.clear()
    _orig_ref = _kro._reference_prices
    _kro._reference_prices = lambda s: (None, None)  # B-1411: no yfinance in tests; band tests patch their own
    _orig_pre_open = _kro._before_equity_open
    _kro._before_equity_open = lambda: False  # B-1380: clock-independent; tests that need it patch it back
    yield
    _kro._before_equity_open = _orig_pre_open
    _kro._reference_prices = _orig_ref
    _kro._RECENT_SL_PLACED.clear()
    _kro._BAND_REF_CACHE.clear()


@pytest.fixture(autouse=True, scope="module")
def _remove_module_temp_dbs():
    """B-1419: tests create DBs with tempfile.mkstemp(suffix=".db") and never delete them (73k files filled the disk).
    Under scripts/run_tests_parallel.py each shard has a private TMPDIR, so at the end of each test module the DBs it
    created there are removed (never the one main.DB_PATH still points at). Off outside the runner (shared /tmp)."""
    import glob
    import os
    import tempfile
    import time as _t
    t0 = _t.time() - 1
    yield
    if os.environ.get("SUITE_PRIVATE_TMP") != "1":
        return
    try:
        import main as _m
        keep = os.path.abspath(str(getattr(_m, "DB_PATH", "")))
    except Exception:
        keep = ""
    for f in glob.glob(os.path.join(tempfile.gettempdir(), "tmp*.db*")):
        try:
            if os.path.abspath(f).split(".db")[0] + ".db" != keep and os.path.getmtime(f) >= t0:
                os.remove(f)
        except OSError:
            pass


# B-1421 (2026-10-29, user: "keep a scheduler which is event based to clean that db automatically"): event = the pytest
# session ends. Every *.db file THIS pytest process created through tempfile.mkstemp is recorded and removed when the
# session finishes, in any mode (plain pytest on the shared /tmp included). Exact paths only, so a concurrent pytest
# run's DBs are never touched.
import tempfile as _tf_b1421

_B1421_CREATED: set = set()
_b1421_orig_mkstemp = _tf_b1421.mkstemp


def _b1421_mkstemp(*a, **kw):
    fd, path = _b1421_orig_mkstemp(*a, **kw)
    if str(path).endswith(".db"):
        _B1421_CREATED.add(str(path))
    return fd, path


_tf_b1421.mkstemp = _b1421_mkstemp


def pytest_sessionfinish(session, exitstatus):
    import os
    for p in list(_B1421_CREATED):
        for f in (p, p + "-wal", p + "-shm", p + "-journal"):
            try:
                os.remove(f)
            except OSError:
                pass
    _B1421_CREATED.clear()


@pytest.fixture(autouse=True)
def _cas_session_gate_off_by_default(monkeypatch, request):
    """B-1444: SL (re)placement is skipped 15:15-09:15 IST (Kotak rejects SL/SL-M in the CAS session). That is
    wall-clock dependent, so tests see an open session unless they patch the gate themselves (a test's own
    monkeypatch runs after this and wins). Explicit-time calls of _exchange_purge_window still hit the real logic."""
    import kotak_real_orders as _kro
    if "b1862" in request.node.nodeid:
        return  # B-1862 tests call the real gate with an explicit time
    monkeypatch.setattr(_kro, "_in_closing_session", lambda now_ist=None: False)
    try:
        import main
    except Exception:
        return
    _orig = main._exchange_purge_window
    monkeypatch.setattr(main, "_exchange_purge_window",
                        lambda now_ist=None: _orig(now_ist) if now_ist is not None else False)


@pytest.fixture(autouse=True)
def _b1448_clear_pending_kotak_sends():
    """B-1448: queued Kotak-send outcomes and the repeat-rejection counter are process-global; never let one
    test's queued rows land in another test's DB."""
    import sys as _sys
    _m = _sys.modules.get("main")
    if _m is not None and hasattr(_m, "_PENDING_KOTAK_SENDS"):
        _m._PENDING_KOTAK_SENDS.clear()
    _k = _sys.modules.get("kotak_real_orders")
    if _k is not None and hasattr(_k, "_LAST_REJECTION"):
        _k._LAST_REJECTION.clear()
    yield


@pytest.fixture(autouse=True)
def _b1464_no_leaked_background_work(request, monkeypatch):
    """B-1464: order-dependent flakes (T1-flag exit, short auto-heal, stray IREDA.NS prefetch, short-signal halts) came
    from daemon threads an EARLIER test left running, acting on whatever DB_PATH / patches a LATER test had set:
    (1) _start_scheduler (test_start_scheduler_concurrent_hydration.py) started the process-lifetime
    'unprotected-backcheck' loop (a full _reconcile_real_positions_core(adopt="*") immediately, then every 300 s, i.e.
    mid-way through some later test) and 'git-tier-push'; (2) any auto-signal test started a 'chan-gap-select' build that
    fetched the whole universe on its own thread. Production is unchanged: tests mark the once-per-process background
    threads as already started (the loops themselves are unit-tested with rounds=N), and the chan_gap universe build is
    an empty stub except in the chan tests, which pass their own builder or call it directly."""
    import main
    monkeypatch.setattr(main, "_BACKGROUND_THREADS_STARTED", True)
    if "chan" not in request.node.fspath.basename:
        monkeypatch.setattr(main, "_chan_gap_build_selection", lambda *a, **k: {})


@pytest.fixture(autouse=True)
def _swing_feed_warm_by_default(request, monkeypatch):
    """B-1561: tests have no Kotak live feed, so during real NSE hours the warm-feed wait would defer every swing pass
    (tests then fail only between 09:15 and 15:30 IST). Only the B-1561 tests exercise the real check."""
    if request.node.fspath.basename == "test_swing_feed_warm_b1561.py":
        return
    import main
    monkeypatch.setattr(main, "_swing_feed_warm", lambda: True)


@pytest.fixture(autouse=True)
def _no_real_contract_notes(monkeypatch):
    """B-1564: ROC tests use synthetic ledgers; the real contract-note file would replace their covered days."""
    import main
    monkeypatch.setattr(main, "ROC_CONTRACT_NOTE_FILE", "/nonexistent/kotak_contract_note_fills.json")


@pytest.fixture(autouse=True)
def _upstash_db_not_stale():
    """B-1574: the stale-database check is decided as 'fresh' for every test; tests/test_upstash_stale_db_b1574.py
    resets it to exercise the check itself."""
    import main as _m
    _m._UPSTASH_STALE_DB.update(checked=True, stale=False, reason="test", heartbeat_age_days=None, at=None)
    _m._upstash_written_keys.clear()
    _m._UPSTASH_PAUSE.update(day="", paused=False, since=None, skipped={})  # B-1576
    _m._upstash_month_prior.clear()  # B-1577
    yield
    _m._UPSTASH_STALE_DB.update(checked=True, stale=False)
    _m._upstash_written_keys.clear()


@pytest.fixture(autouse=True)
def _b1625_pattern_fresh_cache_reset():
    # B-1625: the per-day pattern signal cache is module state; each test starts empty.
    import main
    main._PATTERN_FRESH_CACHE.update(day=None, by_sym={}, dirty=False, restored=False)
    yield
    main._PATTERN_FRESH_CACHE.update(day=None, by_sym={}, dirty=False, restored=False)


@pytest.fixture(autouse=True)
def _isolate_from_repo_paper_journal(monkeypatch, tmp_path):
    # 2026-11-19: docs/trade_outcomes_log.json is the LIVE paper journal (journal-sync commits it); today's real
    # session losses in it tripped the daily loss cap in 16 unrelated tests. Tests read an empty journal unless they
    # point DOCS_TRADE_OUTCOMES_PATH at their own file (test_paper_journal_resurrection does).
    import main
    monkeypatch.setattr(main, "DOCS_TRADE_OUTCOMES_PATH", str(tmp_path / "no_trade_outcomes_log.json"))


@pytest.fixture(autouse=True)
def _real_swing_exit_session_open_by_default(request, monkeypatch):
    """B-1645 gates real swing exits to the NSE session; other tests must not depend on the wall clock."""
    if request.node.fspath.basename in ("test_swing_exit_session_gate_b1645.py", "test_swing_short_cover_gate_b1647.py"):
        return
    try:
        import main
    except Exception:
        return
    monkeypatch.setattr(main, "_real_swing_exit_session_open", lambda ts=None: True)


@pytest.fixture(autouse=True)
def _no_order_log_git_push_on_shutdown(request, monkeypatch):
    """B-1644: the shutdown hook pushes the order log to GitHub; tests never reach the network."""
    if request.node.fspath.basename == "test_order_log_shutdown_push_b1644.py":
        return
    try:
        import main
    except Exception:
        return
    monkeypatch.setattr(main, "_push_order_log_on_shutdown", lambda timeout_s=None: False)


@pytest.fixture(autouse=True)
def _instance_lease_unset_by_default(request, monkeypatch):
    """B-1648: the send lease talks to Upstash; outside its own tests it reads as unset (fail-open, no HTTP), so a
    test that mocks requests.post never sees lease commands."""
    if request.node.fspath.basename == "test_instance_lease_b1648.py":
        return
    import instance_lease
    monkeypatch.setattr(instance_lease, "_creds", lambda: (None, None))
    monkeypatch.setattr(instance_lease, "_state", {"role": "unknown", "holder": None, "checked_at": 0.0,
                                                   "error": None, "claims": 0})


@pytest.fixture(autouse=True)
def _upstash_closed_day_pause_off_except_its_own_tests(request, monkeypatch):
    """B-1697 refuses non-exempt Upstash writes on NSE-closed days of Nov 2026. Mirror tests must not depend on the
    day the suite runs, so the no-argument ("today") form is pinned off; explicit-date calls hit the real function."""
    if request.node.module.__name__.endswith("test_b1697_upstash_closed_day"):
        return
    try:
        import main
    except Exception:
        return
    real = main._upstash_closed_day_pause
    monkeypatch.setattr(main, "_upstash_closed_day_pause", lambda now=None: False if now is None else real(now))


@pytest.fixture(autouse=True)
def _upstash_lean_off_except_its_own_tests(request, monkeypatch):
    """B-1698 lean mode (Nov 2026) changes restore/read-back behaviour; tests must not depend on the run date."""
    if request.node.module.__name__.endswith("test_b1698_upstash_lean"):
        return
    try:
        import main
    except Exception:
        return
    real = main._upstash_lean
    monkeypatch.setattr(main, "_upstash_lean", lambda now=None: False if now is None else real(now))


@pytest.fixture(autouse=True)
def _generic_hydrate_backoff_reset(monkeypatch):
    """B-1698: the restore back-off is per process; a failure in one test must not delay another test's restore."""
    try:
        import main
    except Exception:
        return
    monkeypatch.setattr(main, "_GENERIC_HYDRATE_FAIL", {})


@pytest.fixture(autouse=True)
def _b1700_base_cost_outside_its_test(request, monkeypatch):
    """B-1700: older tests pin View 1 windows to STORED pfnet values; run them at the 0.8% base cost so the product
    re-pricing only applies in tests that exercise it."""
    if "b1700" in request.node.nodeid:
        return
    import strategy_registry as _sr
    monkeypatch.setattr(_sr, "PRODUCT_COST_PCT", {})


@pytest.fixture(autouse=True)
def _b1709_upstash_offhours_clock_independent(monkeypatch):
    """B-1709: the off-hours Upstash block follows the wall clock; tests run with it off unless they set the months."""
    import main as _m
    monkeypatch.setattr(_m, "_UPSTASH_OFFHOURS_ZERO_MONTHS", frozenset())
    monkeypatch.setattr(_m, "_UPSTASH_OFFHOURS_ZERO_ALWAYS", False)  # B-1865: tests opt in
    monkeypatch.setitem(_m._UPSTASH_OFFHOURS, "catchup_pending", False)
    monkeypatch.setitem(_m._UPSTASH_OFFHOURS, "slot_select_deferred", False)


@pytest.fixture(autouse=True)
def _b1712_no_kotak_chain(request, monkeypatch):
    """B-1712: View 6 chains try Kotak first; tests never reach Kotak unless they opt in (marker-free: a test that
    wants the real function restores it with monkeypatch.setattr(main, "_fno_kotak_chain", REAL))."""
    import main as _m
    monkeypatch.setattr(_m, "_fno_kotak_chain", lambda u, e=None: ([], "Kotak off in tests"))


@pytest.fixture(autouse=True)
def _upstash_usage_fresh_each_test(monkeypatch):
    # B-1766: the month budget estimate uses the real date (on the 30th almost nothing is left), so metered use leaked
    # from an earlier test in the same xdist worker pushed _upstash_budget_level() to 2 and skipped writes at random.
    # Each test starts with no metered use; tests of the meter fill it themselves.
    import main
    monkeypatch.setattr(main, "_upstash_usage", {})
    monkeypatch.setattr(main, "_upstash_usage_base", {})
    monkeypatch.setattr(main, "_UPSTASH_TOTALS_MEMO", {})  # B-1968 memos never cross tests
    monkeypatch.setattr(main, "_TODAY_PNL_MEMO", {})


@pytest.fixture(autouse=True)
def _reset_viable_stack_raw_cache():
    """B-1806: the per-process ~3 MB stack read cache must not carry one test's fake Upstash value into the next."""
    try:
        import main
        main._VIABLE_STACK_RAW_CACHE.update(raw=None, ts=0.0)
    except Exception:
        pass
    yield


@pytest.fixture(autouse=True)
def _order_log_restored_by_default(request, monkeypatch):
    # B-1859: the UNLOGGED sweep waits for the order log's git restore. A test DB has no restore, so treat the order
    # log as restored unless the test is B-1859's own (it sets the state itself).
    if "b1859" in request.node.nodeid:
        return
    import main
    monkeypatch.setattr(main, "_git_tier_hydrated", set(main._git_tier_hydrated) | {"real_order_events"})


@pytest.fixture(autouse=True)
def _fno_opt_viab_git_state_isolated():
    """B-1956: the View 6 viability git-restore state (incl. the newest-git fallback row) never leaks between tests."""
    import main as _m
    snap = dict(_m._FNO_OPT_VIAB_GIT_STATE)
    yield
    _m._FNO_OPT_VIAB_GIT_STATE.clear()
    _m._FNO_OPT_VIAB_GIT_STATE.update(snap)


@pytest.fixture(autouse=True)
def _single_leg_budget_unbounded_in_tests(request, monkeypatch):
    """B-1952: tests that predate the cash-budget strike pick see an unbounded budget (ATM strike, old lot sizing),
    except the B-1952 test file itself."""
    if os.path.basename(str(request.fspath)).startswith("test_b1952"):
        return
    import main as _m
    monkeypatch.setattr(_m, "_single_leg_cash_budget", lambda conn: (float("inf"), "test budget unbounded"))


@pytest.fixture(autouse=True)
def _b1960_activity_state_isolated(monkeypatch):
    """B-1959/B-1960: in-process option volume looks and the index band watch never leak between tests, and the
    20 s double look never really sleeps in tests (a test that counts sleeps patches _sleep itself)."""
    import nse_fo_chain
    nse_fo_chain._VOL_SAMPLES.clear()
    nse_fo_chain._OI_FIRST.clear()
    monkeypatch.setattr(nse_fo_chain, "_sleep", lambda s_: None)
    try:
        import main as _m
        _m._index_band_spot.clear()
        _m._real_fo_skip_last.clear()  # B-1961 skipped-row dedupe never leaks between tests
        _m._day_open_acct_cache.update(day=None, value=None, retry_at=0.0, upstash_miss_day=None)  # B-1964
    except Exception:  # noqa: BLE001
        pass
    yield


@pytest.fixture(autouse=True)
def _no_real_scan_wait_sampler(monkeypatch):
    """B-2015: _scan_wait_sampler_start() launches a process-lifetime daemon (B-1968). Under xdist one worker runs many
    tests, so a sampler started by an earlier test kept sampling and added samples to
    test_sample_keys_waiting_thread (2 == 1). Mark it started so no test launches the real thread; tests that
    sample call _scan_wait_sample_once directly."""
    import main
    monkeypatch.setattr(main, "_SCAN_WAIT_SAMPLER", {"started": True, "samples": 0, "error": None})


@pytest.fixture(autouse=True)
def _b1995_b1996_legacy_paths(request, monkeypatch):
    """B-1995/B-1996: existing tests mock kotak_neo.order_report per id and kotak_live_feed.get_live_ticks. Outside
    tests/test_b1994_to_b1998_perf.py, the per-tick SL book cache is off and get_live_tick reads through the
    (possibly patched) get_live_ticks, so those mocks keep driving the code exactly as before."""
    if request.node.module.__name__.endswith("test_b1994_to_b1998_perf"):
        return
    try:
        import main
        import kotak_live_feed as _klf
    except Exception:
        return
    monkeypatch.setattr(main, "_SL_BOOK_BATCH", False)
    monkeypatch.setattr(_klf, "get_live_tick", lambda symbol: (_klf.get_live_ticks() or {}).get(symbol))


@pytest.fixture(autouse=True)
def _b1987_b1983_isolation(monkeypatch):
    """B-1987: order-path reads use kotak_neo.shared_login(), which caches a client for 10 min; a fake client cached by
    one test must never leak into the next (tests patch kotak_neo.login). B-1983: the T1 sellable cap and recent
    top-up memory are per-process state, reset per test. B-1993: the modify re-read wait is 0 s in tests."""
    try:
        import kotak_neo
        kotak_neo.invalidate_session()
    except Exception:
        pass
    try:
        import kotak_real_orders as _kro
        _kro._T1_SELLABLE_CAP.clear()
        _kro._RECENT_TOPUP.clear()
        monkeypatch.setattr(_kro, "MODIFY_RECHECK_S", 0.0)
    except Exception:
        pass
    yield
    try:
        import kotak_neo
        kotak_neo.invalidate_session()
    except Exception:
        pass


@pytest.fixture(autouse=True)
def _b2201_kotak_hold(request, monkeypatch):
    """B-2201: the last look at Kotak before a real order says "nothing held, no order waiting". Tests of the look itself
    (tests/test_b2201_*.py) use the real one."""
    if "test_b2201" in request.node.module.__name__:
        return
    try:
        import main
        monkeypatch.setattr(main, "_kotak_hold_stops_entry", lambda *a, **k: False)
    except Exception:
        pass


@pytest.fixture(autouse=True)
def _b2196_no_split_lookup(request, monkeypatch):
    """B-2196: the split / bonus look before a real buy never leaves the test machine: "looked, nothing found"."""
    try:
        import main
        real = main._recent_split_refusal
        monkeypatch.setattr(main, "_recent_split_refusal", lambda conn, symbol, today=None, actions=None: real(
            conn, symbol, today, actions or (lambda *a: {"events": [], "checked": True})))
    except Exception:
        pass


@pytest.fixture(autouse=True)
def _kotak_balance_reads_ok_except_its_own_tests(request, monkeypatch):
    """B-2247 refuses a new real share entry when the last Kotak balance read failed. Entry tests set the balance themselves and
    never reach Kotak, so for them the read counts as good; test_b2247_balance_unread.py uses the real check."""
    if request.node.fspath.basename == "test_b2247_balance_unread.py":
        return
    import main
    monkeypatch.setattr(main, "_kotak_balance_unread", lambda: None)
    monkeypatch.setattr(main, "REAL_BALANCE_REREAD_WAIT_SEC", 0)


@pytest.fixture(autouse=True)
def _no_top3_list_thread(request, monkeypatch):
    """B-2256: a scan inside a test must not start the morning list's background downloads (they would leak into the next test)."""
    if "test_b2256" not in request.node.nodeid:
        import top3_break
        monkeypatch.setattr(top3_break, "ensure", lambda *a, **k: False)
    if not any(x in request.node.nodeid for x in ("test_b2266", "test_b2267", "test_b2301")):
        import breadth_shares
        monkeypatch.setattr(breadth_shares, "ensure", lambda *a, **k: False)
    if not any(x in request.node.nodeid for x in ("test_b2267", "test_b2281", "test_b2301", "test_b2314", "test_b2375")):   # its checks read NIFTY, India VIX and the live prices
        import market_day
        monkeypatch.setattr(market_day, "due", lambda *a, **k: None)
        monkeypatch.setattr(market_day, "enter", lambda *a, **k: 0)
        monkeypatch.setattr(market_day, "daily", lambda *a, **k: None)
    if "test_b2375" not in request.node.nodeid:   # it reads the daily candles of both indices
        import market_day
        monkeypatch.setattr(market_day, "book_daily", lambda *a, **k: None)
    if "test_b2281" not in request.node.nodeid and "test_b2297" not in request.node.nodeid:   # it reads 15-minute candles and the live prices
        import indicator15
        monkeypatch.setattr(indicator15, "due", lambda *a, **k: None)
        monkeypatch.setattr(indicator15, "step", lambda *a, **k: 0)
        monkeypatch.setattr(indicator15, "index_sell", lambda *a, **k: False)
    if "test_b2308" not in request.node.nodeid:   # it reads candles of the indexes, commodities and the rupee
        import utbot
        monkeypatch.setattr(utbot, "enter", lambda *a, **k: 0)
        monkeypatch.setattr(utbot, "step", lambda *a, **k: 0)
        monkeypatch.setattr(utbot, "step_shares", lambda *a, **k: 0)
        monkeypatch.setattr(utbot, "swing_due", lambda *a, **k: {})
    yield
