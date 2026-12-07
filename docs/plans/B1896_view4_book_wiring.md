# B-1896: View 4 wiring plan for books 7-12 (book789.py / book1012.py)

Status: PLAN (2026-12-07). Decides real entries, so it is shown to the user before any deploy.

## Scope (from strategy_registry, pooled PFnet > 1.00 = the wiring rule)
- 1,178 cells, 17 families, 208 distinct precompute keys (family, variant, tf, param). Cells sharing a key differ
  only in ATR stop multiple / exit mode / hold, so the signal is computed once per key per symbol per closed bar.
- By candle size and max hold (from the tag): 5m hold 40 bars (126 cells), 15m hold 40 (246), 1h hold 40 (323),
  4h hold 30 (240), 1d hold 20 (243).
- Hold length decides the category, not the candle size:
  - 5m, 40 bars = 200 min: intraday. Long -> buy, short -> short (MIS), exit by 15:10 IST at the latest.
  - 15m, 40 bars = 10 h: crosses the close. 1h / 4h / 1d: 6-20 trading days. All multi-day -> swing (CNC).
  - Multi-day SHORT cells (15m 193, 1h 111, 4h 80, 1d 33) cannot be held overnight in cash: paper only,
    unless the user wants them on stock futures (see question 1).

## Build (paper first)
1. `BOOK_CELLS` dict in main.py built at import from the registry: tag -> (module, family, variant, tf, pval, k,
   exit_mode, hold, direction). Registry stays the single source; no hand-typed list.
2. Scan hook: one `_book_scan_signal(df, tag, symbol)` added to the swing `cells` list (like ONEIL_DAILY_CELLS,
   main.py:28481) for 1d/4h/1h/15m long, and to the intraday scan for 5m. Signal on CLOSED bars only, entry next
   bar open. Precompute cached per (symbol, key, last bar ts) so 1,178 cells cost 208 precomputes per symbol.
3. Stop: `book789.stop_price(entry, atr, k, direction)` at entry, frozen; Kotak SL-M placed with the entry (no trade
   without SL). Exits: `book789.exit_reason` via an adapter in the swing exit branch (pattern of
   `_oneil_daily_exit_adapter`, main.py:30277) and the intraday exit loop; 15:10 IST sweep for 5m.
4. Ordering: return per day (ret_per_day_pct from the replay rows) when more cells fire than cash allows.
5. Real gate: View 1 viability (derived from raw metrics, never stored), 25% sector cap, existing swing / equity
   kill switches (no new switch), existing sizing and daily risk caps. Fired-but-rejected -> logged `skipped_*`.
6. State: existing tables (signal_state_swing, intraday positions) carry the tag; no new table, so no new Upstash
   mirror. Tag -> registry map 1:1 (`_STRATEGY_TAG_TO_REGISTRY_NAME`).
7. Tests: shrink OWED_B1886 in tests/test_viable_strategies_wired.py to the short multi-day cells only (or empty);
   per-family signal parity test vs the replay (same bar -> same signal as book*_main_replay); stop always set;
   exit adapter parity; coverage line per category (buy, short, swing; swing-short paper; options/futures/MCX n/a).

## Risk / cost
- Memory on Render: 208 keys x universe on intraday bars is the main cost. Mitigation: only symbols already loaded
  by the scan, cache only the last bar per key, and measure `stage_rss` in paper for 2 days before any real flag.
- 5m cells: many have n < 30 in the replay (PFnet > 1 only on 4-5 trades). They meet the wiring rule, so they are
  wired, but View 1 viability will keep most of them off real money.

## Questions for the user (asked once, with the plan)
1. Multi-day short cells (417): paper only, or real on stock futures where the stock has F&O?
2. Roll-out: wire all 1,178 cells to paper at once (recommended: one deploy, paper P&L visible on /trade-view4),
   real money only after 5 trading days of paper with no memory alarm?

## User decisions (2026-12-07)
1. Multi-day short cells: REAL on stock futures where the stock has F&O (owned by the futures engine, Kotak SL-M
   with the entry, lot sizing under the existing futures risk caps). Stocks without F&O: paper only, logged
   `skipped_no_fno` when a viable cell fires.
2. No paper waiting period: "if they qualify pfnet > 1 then wiring must be done and if they qualify for viability
   condition then they must be doing real money order placing too." Every PFnet > 1 cell is wired; a cell that
   passes View 1 viability places real orders from the first deploy. `stage_rss` is still watched by render-watch.

## Correction (2026-12-07, from book789.INTRADAY)
- The replay's eod flatten applies to 5m AND 15m (`book789.INTRADAY = ("5m","15m")`), so 15m cells are intraday
  (exit by 15:10 IST), not swing. Multi-day short cells = 1h 111 + 4h 80 + 1d 33 = 224 (not 417).
  1h cells are SWING in the registry (was mislabelled BUY).
- Stages: A1 = 1d long (210 cells, swing engine) DONE; A3 = 1h/4h long (372) on the 1h swing pass;
  A2 = 5m/15m long + short intraday (372); B-1901 = 224 multi-day shorts on stock futures.
