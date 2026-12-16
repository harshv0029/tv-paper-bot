"""B-2028 (user 2026-12-16 "Yes build all three"): (a) PSU Banks news sector, (b) soft negative words,
(c) confirmed negative sector news blocks NEW real longs in that sector for the IST day (shorts/exits untouched)."""
import time

import main
import news_signals as ns

NOW = time.time()


def _items(rows):
    return [{"title": t, "source": s, "ts": NOW - 1800} for t, s in rows]


PSU_DAY = [
    ("Rs 48,000 crore market cap wiped out! Why are SBI, PNB, Union Bank & other PSU bank stocks falling?", "zeebiz.com"),
    ("PSU bank stocks slump after Supreme Court ruling on pension updation; Morgan Stanley sees headwind", "Moneycontrol"),
    ("Why are PSU banking stocks falling? Bank of Maharashtra down 11%", "economictimes.com"),
    ("Bank of Maharashtra plunges 9%, PSU banks drag Bank Nifty", "Business Standard"),
    ("HDFC Bank rises 1% on loan growth", "livemint.com"),
]


def test_psu_bank_news_sector_mapping():
    assert ns.news_sector("MAHABANK.NS", "Financial Services") == "PSU Banks"
    assert ns.news_sector("SBIN.NS", "Financial Services") == "PSU Banks"
    assert ns.news_sector("HDFCBANK.NS", "Financial Services") == "Financial Services"
    assert ns.news_sector("XYZ.NS", None) is None
    assert len(ns.PSU_BANK_SYMBOLS) == 12


def test_new_soft_words_score_negative_and_never_hard():
    for t in ("Market cap wiped out in PSU lenders", "Pension burden weighs on state-run banks",
              "Supreme Court ruling a headwind for banks", "PSU bank stocks falling for third day"):
        sc = ns.score_headline(t)
        assert sc["score"] < 0 and sc["hard_neg"] == [], t


def test_psu_shock_blocks_psu_sector_but_not_financial_services():
    ms = ns.market_and_sector_scores(_items(PSU_DAY), NOW)
    psu, fs = ms["sectors"]["PSU Banks"], ms["sectors"]["Financial Services"]
    assert psu["score"] <= -ns.SECTOR_BLOCK_SCORE and len(psu["neg_pubs"]) >= 2
    assert "PSU Banks" in ns.sector_block(psu, "PSU Banks")
    assert ns.sector_block(fs, "Financial Services") is None  # diluted by private-bank news: no block


def test_sector_block_needs_two_trusted_publishers_and_three_headlines():
    one_pub = [(t, "moneycontrol.com") for t, _ in PSU_DAY[:4]]
    assert ns.sector_block(ns.market_and_sector_scores(_items(one_pub), NOW)["sectors"]["PSU Banks"], "PSU Banks") is None
    untrusted = [(t, "blog.example") for t, _ in PSU_DAY[:4]]
    assert ns.sector_block(ns.market_and_sector_scores(_items(untrusted), NOW)["sectors"]["PSU Banks"], "PSU Banks") is None
    two = PSU_DAY[1:3]
    assert ns.sector_block(ns.market_and_sector_scores(_items(two), NOW)["sectors"]["PSU Banks"], "PSU Banks") is None
    assert ns.sector_block(None) is None


def test_gate_blocks_new_longs_only_for_the_day_with_a_live_tick(monkeypatch):
    main._NEWS_ACTIONABLE.clear()
    main._NEWS_SECTOR_BLOCK.clear()
    monkeypatch.setattr(main, "_news_live_ltp", lambda s, t=None: 100.0)
    monkeypatch.setattr(main, "_sector_of_symbol", lambda: {"MAHABANK.NS": "Financial Services",
                                                             "HDFCBANK.NS": "Financial Services"})
    assert main._news_blocks_entry("MAHABANK.NS", "long") is None
    ms = ns.market_and_sector_scores(_items(PSU_DAY), NOW)
    assert main._news_refresh_sector_blocks(ms, NOW) == 1 and "PSU Banks" in main._NEWS_SECTOR_BLOCK
    r = main._news_blocks_entry("MAHABANK.NS", "long")
    assert r and "sector" in r and "PSU Banks" in r
    assert main._news_blocks_entry("MAHABANK.NS", "short") is None  # shorts never blocked by sector news
    assert main._news_blocks_entry("HDFCBANK.NS", "long") is None  # private bank: other sector
    monkeypatch.setattr(main, "_news_live_ltp", lambda s, t=None: 0.0)
    assert main._news_blocks_entry("MAHABANK.NS", "long") is None  # no live tick -> the module does not act
    monkeypatch.setattr(main, "_news_live_ltp", lambda s, t=None: 100.0)
    # recovery later in the day does not lift the block
    main._news_refresh_sector_blocks(ns.market_and_sector_scores(_items(PSU_DAY[4:]), NOW), NOW)
    assert main._news_blocks_entry("MAHABANK.NS", "long")
    # next IST day: the block expires
    assert main._news_refresh_sector_blocks({"sectors": {}}, NOW + 86400) == 0
    assert main._news_blocks_entry("MAHABANK.NS", "long") is None
    main._NEWS_SECTOR_BLOCK.clear()


def test_gate_logs_skipped_news_avoid_for_sector_block(monkeypatch):
    main._NEWS_ACTIONABLE.clear()
    main._NEWS_SECTOR_BLOCK.clear()
    monkeypatch.setattr(main, "_news_live_ltp", lambda s, t=None: 100.0)
    main._news_refresh_sector_blocks(ns.market_and_sector_scores(_items(PSU_DAY), time.time()), time.time())
    logged = []
    monkeypatch.setattr(main, "_log_real_attempt", lambda conn, sym, side, status, **k: logged.append((sym, side, status)))

    class _C:
        def execute(self, *a, **k):
            return self

        def commit(self):
            pass
    assert main._news_gate_entry(_C(), "SBIN.NS", "B", "long", "tag") is True
    assert logged == [("SBIN.NS", "B", "skipped_news_avoid")]
    main._NEWS_SECTOR_BLOCK.clear()


BULL_DAY = [
    ("PSU bank stocks surge after government announces capital infusion", "moneycontrol.com"),
    ("PSU banks rally; brokerage upgrades state-run lenders", "economictimes.com"),
    ("Public sector banks jump to record high on strong results", "livemint.com"),
]


def test_bull_sector_news_blocks_shorts_not_longs(monkeypatch):
    main._NEWS_ACTIONABLE.clear()
    main._NEWS_SECTOR_BLOCK.clear()
    monkeypatch.setattr(main, "_news_live_ltp", lambda s, t=None: 100.0)
    ms = ns.market_and_sector_scores(_items(BULL_DAY), NOW)
    sig = ns.sector_signal(ms["sectors"]["PSU Banks"], "PSU Banks")
    assert sig and sig["direction"] == "bull"
    main._news_refresh_sector_blocks(ms, NOW)
    assert main._news_blocks_entry("SBIN.NS", "short") and main._news_blocks_entry("SBIN.NS", "long") is None
    # a confirmed opposite reading the same day replaces the direction
    main._news_refresh_sector_blocks(ns.market_and_sector_scores(_items(PSU_DAY), NOW), NOW)
    assert main._NEWS_SECTOR_BLOCK["PSU Banks"]["direction"] == "bear"
    assert main._news_blocks_entry("SBIN.NS", "long") and main._news_blocks_entry("SBIN.NS", "short") is None
    main._NEWS_SECTOR_BLOCK.clear()


def test_sector_news_exits_own_positions_against_it_through_their_engine(monkeypatch):
    """Bear PSU news: the bot's own intraday + swing PSU longs exit via their own engines; its short and a
    non-PSU long stay; logged news_sector_exit."""
    import sqlite3
    main._NEWS_ACTIONABLE.clear()
    main._NEWS_SECTOR_BLOCK.clear()
    monkeypatch.setattr(main, "_news_live_ltp", lambda s, t=None: 100.0)
    monkeypatch.setattr(main, "_swing_live_ltp", lambda s: 100.0)
    monkeypatch.setattr(main, "_sector_of_symbol", lambda: {"HDFCBANK.NS": "Financial Services"})
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    for t in ("real_positions", "real_positions_short", "real_positions_swing", "real_positions_swing_short"):
        conn.execute(f"CREATE TABLE {t} (symbol TEXT)")
    conn.execute("CREATE TABLE news_signal_events (ts REAL, day TEXT, symbol TEXT, direction TEXT, kind TEXT, "
                 "category TEXT, action TEXT, reason TEXT, headline TEXT, ref_price REAL, evidence TEXT, mode TEXT, "
                 "actionable INTEGER, tick_live INTEGER, UNIQUE (day, symbol, direction, kind))")
    conn.execute("INSERT INTO real_positions VALUES ('MAHABANK.NS')")
    conn.execute("INSERT INTO real_positions VALUES ('HDFCBANK.NS')")
    conn.execute("INSERT INTO real_positions_swing VALUES ('SBIN.NS')")
    conn.execute("INSERT INTO real_positions_short VALUES ('PNB.NS')")
    calls = []
    for fn in ("_maybe_place_real_exit", "_maybe_place_real_short_exit", "_maybe_place_real_swing_exit",
               "_maybe_place_real_swing_short_exit"):
        monkeypatch.setattr(main, fn, lambda c, sym, reason=None, _f=fn: calls.append((_f, sym, reason)))
    main._news_refresh_sector_blocks(ns.market_and_sector_scores(_items(PSU_DAY), time.time()), time.time())
    done = main._news_exit_real_holdings(conn, time.time())
    assert sorted(d[0] for d in done) == ["MAHABANK.NS", "SBIN.NS"]
    assert {(f, s) for f, s, _ in calls} == {("_maybe_place_real_exit", "MAHABANK.NS"), ("_maybe_place_real_swing_exit", "SBIN.NS")}
    assert all(r.startswith("news_sector_exit") for _, _, r in calls)
    assert main._news_exit_real_holdings(conn, time.time()) == []  # once per symbol/direction/day
    main._NEWS_SECTOR_BLOCK.clear()
