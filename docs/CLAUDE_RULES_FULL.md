# CLAUDE.md — read this before doing anything else

This is a **live, real-money** trading bot (NSE/MCX via Kotak Neo), developed
entirely through Claude Code sessions. Mistakes here cost the user real
money. Read this file fully before touching branches, git history, or
entry/exit/sizing logic.

## Incident: a validated real-money fix was silently lost (2026-09-14)

A prior session implemented and fully validated two exit-logic bug fixes
(RANGE regime's degenerate stop-loss; `trend_weakened` misapplied to RANGE
positions) on branch `claude/determined-meitner-3btijk`, and left them
unmerged pending a user decision — correct discipline. A **later** session,
picking up separate NIFTY200-universe work, reused that same branch name
under this repo's "if the PR for your branch already merged, restart the
branch from main" rule. That rule requires keeping/rebasing any unmerged
commits forward — but the later session force-reset the branch without
first checking for them, silently discarding both validated fixes. The next
session's transfer pack reported them as "done, tested, validated, sitting
on branch X, ready to merge" — which was **no longer true**; the code was
never on `main` and production kept running the buggy versions. The gap was
only caught by chance during unrelated work, by diffing git history instead
of trusting the transfer pack's prose.

**Never let this pattern repeat:**

1. **Before reusing, resetting, or force-pushing to any branch**, run
   `git log --oneline <branch> ^origin/main` (or `git diff main
   origin/<branch> --stat`) and actually look at the output. If it shows
   commits/files beyond what you're about to add, STOP — those are someone
   else's unmerged work. Rebase them forward onto the new base; never
   silently discard them, even if the branch's *named PR* already merged
   (a branch can carry unmerged commits stacked after a merged PR).
2. **A transfer pack, session summary, or your own memory of "what's done"
   is a claim, not a fact.** Before relying on "fix X is validated and
   sitting on branch Y ready to merge" (or similar), verify it against
   actual git state (`git log`, `git diff` against current `main`) —
   especially before making a decision that assumes it's true (shipping,
   skipping re-validation, telling the user it's handled). This cost real
   time and left a known bug live in production for over a day.
3. **After any branch reset/rebase, sanity-check that CLAUDE.md loaded and
   the expected fixes are actually present** in the file (e.g. `grep` for
   the function/constant a prior session said it added) before reporting
   status to the user as unchanged from a prior transfer pack.
4. If you discover a gap like this, **say so plainly and immediately** —
   don't quietly patch around it or bury it in a status update. The user
   needs to know a validated fix regressed out of production.

## Standing real-money discipline (do not relax without explicit user ask)

- Never tune score weights/thresholds/regime boundaries/exit ladder/
  position-sizing based on one replay result, blind. A bad result is a
  trigger to root-cause it, not to nudge a parameter.
- Any change to entry/exit/sizing logic: implement → unit test → full
  pytest suite green → full 52-symbol/60-day validation replay via
  `.github/workflows/universal-score-validation-replay.yml` → report
  results honestly (including when a fix doesn't move the numbers).
- **Before trusting a replay result**, verify the replay driver actually
  calls the changed `main.py` code — it's a semi-independent
  reimplementation, not a call into `main.py`'s live functions for every
  piece of logic, and has drifted before (see git history/commit messages
  around 2026-09-14 sizing/RANGE-stop fixes for a concrete example of this
  exact gotcha).
- Never merge to `main` (via `deploy-gate.yml`) without the user's explicit
  go-ahead.
- Every commit: full test suite green, `ast.parse` sanity check on
  `main.py`, Claude attribution footer.
- **Thumb rule (2026-09-28, explicit user instruction): every strategy —
  new or existing — gets checked for BOTH directions, long (buy-to-sell)
  and short-sell, not just long.** When researching, backtesting, or
  building a strategy, always ask "does this mirror into a short, and
  should it?" as a matter of course, not only when short-selling is
  explicitly requested. Applies going forward to every strategy in this
  codebase, not only the one (RANGE-regime VWAP mean reversion) whose
  short mirror was researched first — see
  `.github/workflows/universal-score-range-short-research.yml` for the
  first application of this rule and why a full TREND-side short mirror
  was scoped out of that first pass (a separate, larger undertaking, not
  a rule exception).
- **REPLACED 2026-12-28 by "Backtest universe: the symbols in real-money trading" (B-2233). The next rule is kept as history.**
- **Thumb rule (2026-09-29, explicit user instruction): every backtest/
  research pass from now on runs on the FULL NSE universe (~2,680 real
  symbols, via `main._load_nse_universe_from_file()`), not a 52-symbol
  or other narrow sample.** A small-sample pilot is fine as a first,
  cheap correctness check, but the result that gets reported/trusted for
  a go/no-go call must be the full-universe number — a 52-symbol sample
  moved PFnet by as much as 0.35 in either direction versus the full
  universe on the same exact strategy (Minervini VCP research,
  2026-09-28/29: 52-symbol PFnet 0.65 vs full-universe PFnet 0.90 on
  n=325 vs n=15 — the small sample wasn't wrong exactly, just too thin to
  trust on its own). **Do not read `main.NSE_FULL_UNIVERSE` for this** -
  by the time a script imports `main`, that name has been reassigned to
  its NIFTY-200 intersection (a separate, live-trading-scope restriction,
  2026-09-14 "trade only in NIFTY 200" instruction) and silently returns
  only ~200 symbols. Call `_load_nse_universe_from_file()` directly for
  research to get the true, unrestricted full universe.
- **Thumb rule (2026-09-29, explicit user instruction): a strategy is not
  confined to one `TradeCategory`.** The same validated strategy can
  independently qualify for, and be ranked in, more than one of
  `strategy_registry.py`'s 5 category leaderboards at once (short_sell,
  buy, swing, futures, options) — categories are independent leaderboards
  a strategy can sit on zero, one, or several of, never a partition that
  forces a single home. `StrategyDef.categories` is a tuple for exactly
  this reason. Adding a strategy to a second category still requires its
  own separately validated `Metrics`/evidence pointer for that category's
  actual entry/exit mechanics — never inherit a PFnet untested there just
  because the strategy already cleared a different category elsewhere.
- **Thumb rule (2026-09-29, explicit user instruction): each category's
  top-5 leaderboard is a standing, ever-growing pool, never a one-time
  snapshot.** Every strategy tried, in every category it qualifies for,
  gets registered with its real metrics (never omitted for looking bad),
  and the top-5 keeps updating to prefer whichever validated strategy is
  actually best the instant a better one clears validation — see
  `strategy_registry.py`'s `leaderboard()`. This bounds live monitoring
  cost by construction, not by registry size: 5 categories × top 5
  strategies each = **25 strategy-checks per stock/asset unit per
  round-robin monitoring cycle**, however many strategies have ever been
  registered or tried historically. Growing the overall registry never
  grows per-stock monitoring cost — only which (up to) 25 checks actually
  run each cycle changes as better strategies displace worse ones.
- **Thumb rule (2026-09-29, explicit user instruction): keep searching for
  better algorithms from a variety of sources, and test every strategy
  across multiple candle sizes, not just parameter nudges on what's
  already in this repo.** Two standing habits, applied whenever research/
  strategy-building work happens here (on request, not as an unattended
  background job — the user explicitly chose "standing discipline, not an
  automated daily Routine" when this was raised):
  1. Candidate strategies should keep coming from outside this repo's own
     trial-and-error too — named/documented approaches from TA literature,
     other markets, web research — not only factor tweaks on strategies
     already tried here.
  2. Every strategy (new or existing) should be tried across multiple
     candle sizes/timeframes as a matter of course — **1m, 5m, 15m, 1h,
     4h**, plus whatever timeframe actually fits its own use case (e.g.
     1d for swing strategies like gap-and-go/Minervini VCP) — not just
     the one timeframe it happened to be built on. A strategy's edge can
     look completely different at another granularity; the RANGE VWAP
     short mirror, the TREND-down short mirror, and the RSI-overbought
     fade were all tested only at 5m this session and have never been
     re-checked at another candle size.
  Every other standing rule here still applies to this: no tuning blind
  off one variant's result, full-universe validation before trusting a
  number, and calling the real `main.py` function (not a reimplementation)
  for anything that will actually inform a go/no-go call.
- **Thumb rule (2026-09-29, explicit user instruction, after a same-day
  revert): ask before creating any new real-trading kill switch.** Never
  add a new `is_real_*_trading_enabled()` / `REAL_*_TRADING_ENABLED`
  env-var gate on your own initiative, even to isolate a newly-wired
  strategy "safely." The user wants exactly **one** switch for manually
  shutting down live trading, not a growing set of category-specific
  switches they can't track on Render — see the incident: a
  `REAL_MINERVINI_VCP_TRADING_ENABLED` switch was built unasked when
  Minervini VCP was wired into the live swing scan, and was reverted the
  same day once flagged ("I just want one switch... not many trading
  switches which I will not able to track"). `is_real_trading_enabled`
  (equity), `is_real_fo_trading_enabled` (F&O), and
  `is_real_swing_trading_enabled` (swing, now shared by both gap_and_go
  and Minervini VCP) already exist from before this rule and are NOT to
  be treated as precedent for adding more — any new strategy needing real-
  order gating shares whichever of these three already fits its asset
  class/timeframe, unless the user explicitly asks for a new one.
- **Thumb rule (2026-09-29, explicit user instruction): whenever the user
  shares a book, PDF, or other resource, extract and try EVERY strategy it
  describes — never skip any, never cherry-pick only the ones that look
  most promising on a first read.** Each one gets the full established
  cycle, no shortcuts: implement (or faithfully reimplement for research)
  → unit test → full-universe validation replay calling the real `main.py`
  functions → test across candle sizes per the 2026-09-29 candle-size
  thumb rule where the strategy's own timeframe isn't obviously fixed →
  report the honest result → add it to `strategy_registry.py`'s pool with
  its real metrics regardless of outcome (a strategy that fails is still
  record-worthy - see this file's own PFNET_LIVE_FLOOR/is_viable()
  discipline). The explicit goal behind this (user's own words): "create
  such universe with time and be profitable as per your hybrid strategy,
  learn from your workings and mistakes" - the strategy pool is meant to
  keep growing from real outside sources (not just this repo's own trial-
  and-error) until a genuinely profitable combination emerges, and every
  documented failure (the short-selling research log, the Minervini VCP
  log) is itself the record of what's already been tried, so the search
  never blindly repeats it.
- **Thumb rule (2026-09-29, explicit user instruction): whenever a
  `strategy_registry.py` change shifts any category's top-5 leaderboard
  ranking, the trade-view dashboard must reflect it automatically post-
  merge - never a separate "go update the dashboard" step.** This is
  already how it's built, and must stay that way: `static/trade-view.html`
  fetches `GET /strategy-leaderboard` fresh on every ~10s poll cycle, and
  that endpoint (`main.strategy_leaderboard()`) calls
  `strategy_registry.leaderboard()` live, straight off the current
  `REGISTRY` - there is no hardcoded snapshot, cached table, or build step
  anywhere in between. The instruction that prompted this rule (after
  `gap_and_go_short_fade`'s registration flipped short_sell's #1 slot,
  2026-09-29): merging a registry change is the ONLY step required for the
  dashboard's Category/Rank/Strategy/PFnet/Win% columns (both per-trade-
  row and the appended full-leaderboard block) to pick up the new
  ranking - the next page load after deploy already shows it. If a future
  change to either file ever breaks this (e.g. caching the leaderboard
  response, hardcoding rows, or gating the fetch behind something that
  isn't "every poll"), that regresses this rule and must be fixed, not
  worked around with a manual re-sync step.
- **Thumb rule (2026-09-30, explicit user instruction, MFSL.NS incident:
  a genuinely bot-placed real position sat open with ZERO stop-loss
  order anywhere at Kotak, unnoticed until a human happened to see it on
  the dashboard - "Make sure that this does not repeat... Do some back
  check during live market or live trades"): a periodic backcheck against
  Kotak's own order book, verifying EVERY currently-open real position
  (tracked or not in this app's own tables, long or short) actually has a
  live resting stop-loss, must keep running at least every 5 minutes
  during market hours, for as long as this bot places real orders - never
  relaxed to a slower cadence, disabled, or narrowed to only
  this-app-tracked positions without an explicit user ask.** This is
  `main._find_unprotected_open_positions` (called from
  `_reconcile_real_positions_core` on every run, deliberately NOT gated
  by `adopt` and NOT filtered by this app's own order tag - an
  unprotected position is unprotected real money whether or not this app
  placed it), `.github/workflows/kotak-reconcile.yml`'s `*/5 3-10 * * 1-5`
  cron (tightened from */15 for exactly this), the persisted
  `real_protection_snapshot` table, the no-token `GET
  /real-protection-status` endpoint, and `static/trade-view.html`'s red
  banner fed by it (shown for a genuinely unprotected position AND for a
  stale/missing check - an old "all clear" must never be read as a
  current one, since that silence is exactly what let MFSL go unnoticed).
  Root cause behind the incident itself: `real_positions`' own tracking
  row for MFSL was lost after entry (a crash/restart between Kotak
  confirming the fill and this app's local INSERT is the leading
  hypothesis - never fully confirmed, since the position was adopted and
  protected before a root-cause investigation could be completed), and
  every OTHER piece of this app's own SL logic (`_maybe_sync_real_stop_loss`,
  the governance-backfill block) only ever manages rows it still has a
  local tracking row for - none of them would have caught this on their
  own, which is exactly why this check deliberately goes straight to
  Kotak's own ground truth instead of trusting any local table. Applies
  going forward to every new real-order code path added to this bot (a
  new asset class, a new order type, a new strategy wired into real
  trading): before shipping it, confirm a position it opens is still
  covered by this SAME backcheck (matched by `kotak_open_by_trdsym`'s own
  long/short net-qty sign, not by strategy or asset-class-specific logic)
  - detection alone is not enough (see the next paragraph on auto-heal).
- **Thumb rule (2026-09-30, explicit user instruction, same MFSL.NS
  incident: "For short positions and all live positions make it auto
  heal"): detection (the backcheck above) is not sufficient on its own -
  a real position with no live stop-loss, long or short, tracked or not,
  must get a protective order placed AUTOMATICALLY, not just flagged for
  a human to fix by hand.** Long positions already had this since
  2026-09-08 (`_reconcile_real_positions_core`'s adopt block +
  governance-backfill loop, which places a real SL synchronously in the
  SAME request rather than waiting for a scheduler tick that a wrapping
  git-push/restart could lose the race against). Shorts did NOT - short
  auto-adopt and the short governance-backfill's synchronous SL placement
  (mirroring the long path exactly: `_kotak_symbol_still_open_short`,
  `_ensure_signal_state_for_real_position_short`,
  `kotak_real_orders.place_real_short_stop_loss` called from
  `_reconcile_real_positions_core`'s own short-specific backfill loop)
  were built this same day to close that asymmetry - this is what "make
  it auto heal" means concretely: not a louder alarm, an actual fix,
  attempted every single reconcile run (every 5 min) for every open
  position this app can safely act on. The one boundary this auto-heal
  deliberately does NOT cross, matching the adopt block's own pre-existing
  safety philosophy (own docstring: "auto-adopting a position this app
  didn't open and doesn't know the intended stop/target... risks the kill
  switch or scheduler later acting on it with no real context"): a
  position's ENTRY gets adopted-and-governed either way (bot-placed or
  manually placed at Kotak directly - explicit 2026-09-08 precedent,
  unchanged), but this app only ever computes/places a stop off ITS OWN
  WATCHLIST risk config applied to the real entry price, never a stop
  level guessed for a position with no derivable risk config at all. A
  case that still can't be auto-healed (no WATCHLIST entry, entry price
  unrecoverable, or the placement itself fails - e.g. margin/T1) still
  surfaces loudly through the backcheck above and must keep doing so -
  auto-heal narrows how often the alarm fires, it does not replace the
  alarm. **Update, same day:** `_maybe_sync_real_stop_loss_short` (the
  30-second-tick trailing-stop/retry/degraded-protection engine, full
  parity with the long side's `_maybe_sync_real_stop_loss`, wired into
  the scheduler tick's own short-scan block) was built the same day this
  rule was written, closing the gap described in the paragraph below -
  a short position's stop now trails and self-heals on the SAME cadence
  as a long's (every tick, not just every 5 min), using
  `_real_held_qty_short`/`_reconcile_real_qty_short`,
  `_place_real_stop_loss_with_retry_short`,
  `_mark_protection_degraded_short`/`_clear_protection_degraded_short`,
  and `kotak_real_orders.cancel_existing_resting_sl_short` alongside the
  already-generic (order-id/symbol/capital-keyed, direction-agnostic)
  `_real_sl_order_is_live`, `_is_t1_restricted`/`_flag_if_t1_restricted`,
  `_protection_degraded_timeout_seconds`, and
  `is_cas_transition_rejection`, which needed no short-specific copies at
  all. Emergency escalation covers (`_maybe_place_real_short_exit`, a
  buy-to-cover) rather than sells - never the long side's exit function
  for a short position. The paragraph immediately below is kept for the
  historical record of the gap and the reasoning that motivated closing
  it, not because the gap is still open.
  rather than assuming it automatically is.
- **Thumb rule (2026-09-30, explicit user instruction, second live
  occurrence of the MFSL.NS pattern - TCS.NS and INDIANB.NS both sat with
  NO live resting stop-loss at Kotak for a real stretch of market time,
  found by the user directly on the Kotak app, not by this app's own
  dashboard): the "unprotected position backcheck every 5 min during
  market hours" rule above must never depend solely on an external
  scheduler's own reliability.** Root cause of this second occurrence:
  the entire guarantee lived in `kotak-reconcile.yml`'s GitHub Actions
  cron (`*/5 3-10 * * 1-5`) - checking that workflow's own `event:
  schedule` run history (not `workflow_dispatch`) showed real gaps of
  5-8+ hours between fires on 2026-09-28/29/30, not the ~5 min the cron
  string calls for. GitHub's own docs warn scheduled workflows "can be
  delayed during periods of high load," and this repo dispatches an
  unusually high volume of other workflow runs - empirically, GitHub was
  not honoring this repo's `*/5` schedule at anywhere near that cadence.
  Fix: `_scheduler_tick` (the in-process ~30s loop already proven
  reliable all session - it's what runs `_maybe_sync_real_stop_loss`/
  `_maybe_sync_real_stop_loss_short` every tick) now ALSO calls
  `_reconcile_real_positions_core(adopt="*")` every
  `_UNPROTECTED_BACKCHECK_EVERY_N_TICKS` ticks (~5 min), so the 5-min
  guarantee is enforced by this process itself, not by any external
  scheduler. `kotak-reconcile.yml`'s cron stays as a secondary check plus
  the durable git-log audit trail (`docs/real_reconcile_log.json`), never
  removed just because the in-process path now covers the primary
  guarantee. Applies going forward: any future "must run periodically"
  real-money safety rule in this file should default to an in-process
  scheduler-tick mechanism first, and treat a GitHub Actions cron as a
  secondary/audit layer only - not the other way around.
- **Thumb rule (2026-09-30, explicit user instruction): every request
  this app sends to Kotak to place, modify, or cancel a real order must
  be based on freshly-fetched live account state, not a trusted local
  cache.** The user's own words: "Before each request in order book, U
  must fetch All live trades taken and All order requested parked at
  trading account side. Based on that and ur logic, U request for next
  order." Concretely: before deciding the next real-order action for a
  symbol, fetch Kotak's own `positions()`/`order_report()` (or reuse a
  same-request fetch no older than that decision) rather than trusting
  this app's own DB columns (`sl_order_id`, `real_positions.qty`, etc.)
  as ground truth for whether a resting order is actually still live.
  This is already the pattern the 2026-09-30 short per-tick engine and
  `_reconcile_real_positions_core` follow (`_real_sl_order_is_live`
  checks the live order_report, not just whether `sl_order_id` is
  non-NULL locally; `_reconcile_real_positions_core` re-fetches
  `order_rows` fresh immediately before its own unprotected-check so a
  position it just healed isn't flagged stale) - this rule makes that
  discipline explicit and standing for every current AND future real-
  order code path, not just the ones that happened to need it so far.
  Never add a new real-order code path that decides its next action off
  a locally-cached order/position field without a live Kotak fetch (or a
  fetch fresh enough within the same request) to confirm it first.
- **Thumb rule (2026-09-30, explicit user instruction, confirmed via
  AskUserQuestion after being shown the actual consequence: "Yes -
  disable non-viable live strategies now"): a NEW real position may only
  ever be opened for a strategy whose strategy_registry.py metrics clear
  PFnet >= PFNET_LIVE_FLOOR (1.0), across every category (buy, short_sell,
  swing, futures, options).** This is `_is_strategy_viable_for_real_money`
  (main.py), wired into the three NEW-entry functions
  (`_maybe_place_real_entry`, `_maybe_place_real_short_entry`,
  `_maybe_place_real_swing_entry`) via `_STRATEGY_TAG_TO_REGISTRY_NAME`'s
  strategy-tag-to-registry-name mapping - fails CLOSED on anything
  unrecognized or unmeasured, since real money should never go where
  there's no evidence of clearing breakeven. It is a PERMANENT, registry-
  driven gate, not a one-time manual disable: if a currently-blocked
  strategy is later re-validated at PFnet >= 1 (or a new one clears it),
  the gate opens automatically the next tick with no code change; a
  currently-live strategy that later degrades below the floor is blocked
  automatically too. Deliberately NOT a new env-var kill switch (this
  file's own "ask before creating any new real-trading kill switch"
  rule, and no new switch was asked for here) - it only ever governs
  whether a brand NEW position opens; it is never referenced from an
  exit/SL-sync/auto-heal function, so a position already open when its
  strategy fails the floor is still fully protected/managed/closeable,
  never orphaned by this gate.
  As of 2026-09-30, this means REAL intraday trading is effectively
  paused on both sides: `universal_score` (the only strategy tag every
  WATCHLIST symbol uses for long intraday, PFnet 0.05) and both short
  engines (`range_short_staged_ladder` 0.21, `trend_down_momentum_short`
  0.09) are all blocked - nothing currently registered replaces them.
  Real swing trading continues for `gap_and_go` (PFnet 1.65, viable) but
  NOT for `minervini_vcp` (PFnet 0.908, just under the floor - confirmed
  via that registry entry's own `source` field pointing at the exact live
  `minervini_vcp_entry_signal`/`minervini_vcp_exit_reason` functions,
  never guessed from the name). Futures/options have no real order-
  placement path at all regardless of this gate. Paper trading (the
  non-real engine) is completely unaffected - this gate only ever
  touches whether a paper signal gets MIRRORED as a real order.
  Companion change, same instruction: the trade-view dashboard's
  `/strategy-leaderboard` now calls `strategy_registry.viable_leaderboard()`
  instead of `leaderboard(top_n=5)` - every strategy per category that
  clears the floor, unbounded, never just a top-5-by-rank view that could
  include a non-viable strategy. Deliberately did NOT touch
  `TOP_N_PER_CATEGORY`/`leaderboard()`/`top_strategies_for_monitoring()`
  themselves (a separate, unrelated live-monitoring-cost-bounding
  mechanism per the 2026-09-29 "25 checks per cycle" thumb rule) or
  `all_strategies_info()`'s own per-trade-row Category/Rank lookup
  (deliberately still shows a non-viable strategy's actual rank, per its
  own 2026-09-30 fix for the "blank cell" bug earlier this session - see
  that function's own docstring for why "viable-only" there would
  regress it).
- **Thumb rule (2026-09-30, explicit user instruction): a single full-
  universe validation replay is a BASELINE, never the last word - every
  strategy backtest from now on also sweeps (a) parameter values, plus/
  minus around the baseline, and (b) candle size where the strategy's own
  design is bar-size-agnostic, before its result is treated as final for
  a viability/go-no-go call.** Prompted by failed_breakout_short's own
  baseline (run 36712440006, PFnet 0.657): its exit-reason breakdown
  showed trail_stop_hit (71% of trades) as a clear net loser (PFnet
  0.138) while trades surviving to the max_hold_timeout were extremely
  profitable (PFnet 47.3) - a specific, data-motivated lever
  (FAILED_BREAKOUT_ATR_STOP_MULT) worth sweeping, not something to notice
  and leave on the table. This is NOT the "never tune blind off one
  result" rule's exception - it's what that rule always meant by the
  sanctioned alternative to blind tuning: a STRUCTURED, HYPOTHESIS-
  DRIVEN sweep across several values, each one independently full-
  universe validated calling the real main.py function (never a
  reimplementation), with every result reported honestly - not eyeballing
  one bad number and nudging a constant. See
  `failed-breakout-short-atr-mult-sweep-research.yml` for the pattern:
  same replay_symbol loop as the baseline replay, the ONE constant being
  swept overridden on the `main` module before the loop runs (so the real
  exit function reads it fresh, unmodified otherwise), matrixed across
  several candidate values in one workflow dispatch.
  Explicit sub-rule on holding period, same instruction: if a sweep or a
  baseline's own exit-reason breakdown shows a specific holding-period
  behavior is what actually drives the good numbers (here: surviving to
  the full 30-day max-hold), and a parameter change can make that
  intrinsic to the strategy's own design (e.g., a wider trail multiplier
  so trades naturally run longer instead of getting stopped early) -
  adopt whichever swept variant genuinely clears PFNET_LIVE_FLOOR and
  register it under strategy_registry.py's viable category for
  implementation, not just as a research curiosity. But prefer a
  SHORTER average holding period over a longer one whenever a swept
  variant achieves comparable-or-better PFnet with less time-in-trade -
  faster capital turnover for the same or better edge is strictly
  preferable, never chase a long hold for its own sake once a shorter,
  equally-or-more-profitable alternative is on the table from the same
  sweep.
  Candle-size sweep is NOT universal - a strategy whose lookback/hold
  constants are expressed in whole trading DAYS via bar-index arithmetic
  (failed_breakout_short's own resistance-lookback/exclude-window/max-
  hold constants, for example) isn't bar-size-agnostic without first
  re-deriving every one of those constants in bar-count terms for the
  new granularity - flag that honestly as a separate, larger piece of
  work rather than silently skipping the sweep or faking it with a
  resample. A strategy built bar-size-agnostically from the start (ATR/
  bar-count based constants, like Gap-Up Fade) can sweep candle size
  directly by just changing the replay's own INTERVAL/PERIOD.
- **Thumb rule (2026-09-30, explicit user instruction: "Multiplying money
  in shorter duration is always preferable... Make it part of thumb rule.
  Always."): faster capital turnover is a standing, ALWAYS-ON preference
  across every strategy decision in this codebase, not just the sweep
  tie-break above.** The sweep-specific "prefer shorter hold over longer
  when PFnet is comparable-or-better" rule immediately above is one
  application of this; this rule generalizes it to every place a choice
  gets made between strategies/variants of otherwise similar quality:
  registering a strategy in `strategy_registry.py`, choosing which
  viable strategy a symbol trades when more than one qualifies, ranking
  within `viable_leaderboard()`/`leaderboard()`, and picking which
  candidate to pursue further in research. The comparison is always
  PFnet (or equivalent risk-adjusted edge) per unit of TIME held, not raw
  PFnet alone - a strategy that turns capital over faster for the same or
  better edge compounds more real money per calendar day and is always
  preferable, all else equal.
  This does NOT override PFNET_LIVE_FLOOR or any other viability gate -
  a faster but non-viable (PFnet < 1) strategy is still non-viable and
  still blocked from real money by `_is_strategy_viable_for_real_money`;
  speed is a tie-breaker/ranking preference among strategies that already
  clear the bar, never a reason to admit one that doesn't. It also does
  NOT excuse skipping full-universe validation or the parameter/candle-
  size sweep discipline above to chase a faster number quickly - "always
  preferable" means always weighed honestly with real validated metrics,
  never estimated or assumed to save time.
- **Override (2026-10-01, explicit user instruction, after being shown the
  conflict and confirming anyway): the 2026-09-21 "no entries 9:15-9:30"
  rule is lifted.** `NO_ENTRY_WINDOW_AFTER_OPEN_MINUTES` (main.py) changed
  15 -> 0 (constant kept, not deleted, for easy reversal). User's stated
  reasoning: "Since you back tested for 9:15 till market closing You can
  take trade for all category... All starting 9:15am." Two things were
  surfaced before this was applied, both still true and worth remembering:
  (1) this gate only ever existed in the long intraday engine
  (`_auto_signal_core`) - short entries (`_short_signal_core`) and swing
  (`_run_swing_scan`) already had no equivalent restriction, so they were
  already effectively "starting at 9:15"; (2) no full-universe replay has
  ever separately broken out the 9:15-9:30 trades' own PFnet from the
  pooled number - the original 2026-09-21 rule was a microstructure
  judgment call (opening-auction imbalance, indicators short on same-
  session data), not something the backtests specifically validated one
  way or the other for that window. The user was shown both points via
  AskUserQuestion and explicitly chose to remove the gate anyway rather
  than shrink it or measure the window's own numbers first - this is a
  deliberate, informed override, not evidence the opening-volatility
  concern was wrong. Futures/options were also named in the same
  instruction but have NO real order-placement path at all (per the
  PFnet-gate rule above) - nothing to change there; this override only
  has any live effect on the long intraday engine, since short/swing
  already behaved this way.
- **Thumb rule (2026-10-05, explicit user instruction): a different
  strategy tag/name is never silently treated as the same strategy as
  another, even when it currently maps to the same registry entry,
  metrics, or outcome - keep every distinctly-named tag as its OWN
  separate row/record. A different name is evidence of a real,
  deliberate variation until shown otherwise; collapsing two names into
  one on the assumption they're duplicates is the mistake this rule
  forbids, not something to do first and ask about later.** Prompted by
  `/strategy-scan-activity`'s first cut (same session): `gap_and_go` and
  `orb-swing-gap-and-go` both resolve to the `gap_and_go_swing` registry
  entry via `_STRATEGY_TAG_TO_REGISTRY_NAME`, so the endpoint deduped them
  into a single row "to avoid showing the same strategy twice" - reverted
  per this instruction into two separate rows, even though
  `orb-swing-gap-and-go` has zero other reference anywhere in `main.py`
  (confirmed by grep) and will read `scans_today=0` forever unless
  something is actually wired to record scans under it. That zero is the
  correct, honest thing to show - "this tag is registered but nothing
  currently uses it" - not a defect to paper over by merging it into a
  same-registry sibling. Applies everywhere in this codebase a tag/name
  comparison could tempt a "these are basically the same thing" shortcut:
  registry entries, dashboard rows, aggregation keys, scan/entry counters,
  leaderboard rows - never fold two differently-named things together
  without the user explicitly confirming they really are one thing wearing
  two names, and even then, say so plainly rather than merging silently.
- **Thumb rule (2026-10-05, explicit user instruction): all strategy
  research from now on follows the combinatorial Indicator Repository
  methodology in `docs/INDICATOR_COMBINATORICS_METHODOLOGY.md` - read
  that file in full before starting any new indicator/strategy research
  pass.** Summary (full spec in that file): build a catalog of every
  indicator this repo has (most already exist as atomic single-indicator
  branches in `main.add_strategy_signal`, e.g. `rsi_reversal`,
  `macd_cross`, `bollinger_mean_reversion`, plus standalone research-stage
  functions like order-block delta and Volume Profile/POC). For each
  indicator, sweep its FULL internal parameter grid (every variant, not a
  handful of eyeballed values) and validate each variant standalone as its
  own strategy. Then combine indicators pairwise (both role orderings -
  which one triggers vs. which one filters - per the user's "5P4
  permutation" framing, not just which variants are paired), then
  triple-wise, across multiple timeframes. When a genuinely new indicator
  is found later (a new book, a new web search), it gets tested standalone
  and then combined with EVERY non-empty subset of the existing indicator
  pool, not just a convenient few - the full power-set recursion, flagged
  honestly as exponential, with any prioritization-for-tractability
  surfaced plainly rather than silently narrowing the rule. Every other
  standing rule above still applies unchanged to every cell of this grid:
  real `main.py` functions over reimplementations, full-universe
  validation, cost-aware sizing, both directions, candle-size sweep, never
  tune blind, register every variant/combo tried with real metrics (pass
  or fail), `PFNET_LIVE_FLOOR` gates real money, faster turnover as
  tie-break, and never silently merge two differently-tagged
  variants/combos (the rule immediately above, now explicitly extended to
  this entire combinatorial search).
- **Incident (2026-10-05): a real swing position's strategy identity and
  stop-loss were both lost to restart amnesia, and nothing closer than a
  once-a-day retry existed to auto-heal it.** Live NYKAA.NS, found by the
  user directly (dashboard showed its own strategy flip from `gap_and_go`
  in the morning to `universal-score` later the same day; Kotak's app
  showed no resting SL at either point). Root cause, confirmed from code:
  `real_positions_swing` (built 2026-09-22) was never added to the Upstash
  Redis durability mirror `real_positions` got 2026-09-08 and
  `real_positions_short` got 2026-09-30 - Render's free tier has no
  persistent disk, so a restart silently wiped NYKAA's own
  `real_positions_swing` row. The next reconcile (`adopt="*"`) could no
  longer tell this was a swing position - the 2026-09-30
  `our_swing_trdsyms` exclusion check (`_reconcile_real_positions_core`)
  only works while that row still exists - and re-adopted NYKAA into the
  WRONG table (`real_positions`, intraday) with a NULL strategy (that
  adopt path's own INSERT never sets one), losing the swing engine's own
  governance in the process. Separately, even without the misadoption:
  the swing engine's OWN SL retry (`_maybe_sync_real_swing_stop_loss`)
  only ever ran once per IST day with no escalation (its own docstring:
  "explicitly deferred, not silently dropped") - a real gap against the
  standing "every open position, long or short, tracked or not, checked
  and auto-healed every 5 minutes" rule above, which intraday long/short
  already had and swing never received. Fixed same day:
  `_sync_real_positions_swing_external`/
  `hydrate_real_positions_swing_from_external` (mirroring the existing
  long/short pattern exactly, wired into every mutation site and startup
  hydration) plus a swing governance-backfill block in
  `_reconcile_real_positions_core` that retries a missing swing SL on
  EVERY reconcile call (now every 5 min), not just once a day. 12 new
  tests (`tests/test_real_positions_swing_external.py`), full suite
  green. Applies going forward: any future new real-position table
  (a new asset class, a new engine) must get BOTH the Upstash durability
  mirror AND a 5-minute governance-backfill entry from the moment it's
  built, never added later as a follow-up once an incident forces it -
  this is the second time that exact sequencing mistake has happened
  (`real_positions_short` 2026-09-30, `real_positions_swing` 2026-10-05).
- **Thumb rule (2026-10-05, explicit user instruction): every variant of any strategy is its OWN strategy, named by the canonical convention below. Never pool, average, alias or reuse a name across variants.** No single worldwide standard for strategy naming exists; this composes established conventions (PEP 8 snake_case, SemVer-style versioning, exchange/TradingView timeframe codes) into one grammar.
  - **Grammar:** `<family>__<variant>__<dir>__<tf>__<params>__v<N>`, fields separated by a double underscore, all lowercase `[a-z0-9_]` so it is safe in filenames, SQL, URLs and workflow matrices.
    - `family`: indicator or pattern (`fvg3c`, `adx_di`, `order_block_delta`, `volume_profile_poc`).
    - `variant`: the rule or state within the family (`valid_retest`, `breakaway`, `rejection`, `cross`).
    - `dir`: `long` or `short`. A mirror is always a separate strategy, never a flag on the original.
    - `tf`: `1m` `5m` `15m` `1h` `4h` `1d`.
    - `params`: every swept parameter as `key` + value, keys in alphabetical order, joined by a single underscore; a decimal point is written `d` (`atr1d5` = ATR multiple 1.5; `p14`; `bt60`).
    - `v<N>`: integer logic version. A parameter change makes a NEW tag at the same `v`. A change to the rule logic bumps `v`. An old version stays registered with its metrics.
  - **Combinations** (INDICATOR_COMBINATORICS_METHODOLOGY.md): `<trigger_tag>__x__<filter_tag>`, trigger first. Both role orderings are separate strategies.
  - **Immutability:** a name is never renamed, reused or deleted. A failed or retired variant stays in `strategy_registry.py` with its real metrics.
  - **Legacy tags** (`gap_and_go`, `minervini_vcp`, `orb-universal-score`, ...) are grandfathered unchanged. The grammar applies to all new work.
  - **Example:** `fvg3c__valid_retest__short__5m__bt60_cb3_bnd13__v1`.
- **Thumb rule (2026-10-05, explicit user instruction): `docs/ACTIONABLES_BACKLOG.md`
  is the single product backlog for every actionable, and nothing may live only
  in chat or a transfer pack.** The instant any actionable surfaces (a pending
  workflow result, an unmerged commit, a follow-up flagged in a workflow header,
  a parked item, a user request not finished this turn), append it as a row there
  with status/priority/notes. Every session starts by reading that table and picks
  its next work from it; items are closed/updated in the same commit as the work
  that moves them (status + date + evidence: run id, commit, URL). Never delete a
  row — close it. Before writing any transfer pack, reconcile it against the table
  so no item is dropped; the pack should reference the table, not replace it.
- **Override (2026-10-05, explicit user instruction, confirmed via AskUserQuestion
  after being shown the gap): `order_block_delta` and `volume_profile_poc` are
  wired into the live swing scan with REAL-money mirroring ON from the first
  deploy, before any replay has called the main.py ports.** User's words:
  "make viable strategies in the live wiring" -> "Port and real money now". What
  was disclosed and chosen anyway: (1) both existed only as research code embedded
  in `order-block-delta-research.yml` / `volume-profile-poc-liquidity-research.yml`;
  main.py's `order_block_entry_signal`/`volume_profile_poc_entry_signal` (+ exit
  fns) are ports whose constants/arithmetic were copied verbatim but have NOT been
  validated by a replay calling them - their registry PFnets (1.062 / 1.025) come
  from the research implementations; (2) both margins over PFNET_LIVE_FLOOR are
  thin and sit entirely on 30-day max-hold survivors (trail stops lose, PFnet
  ~0.3). Owed, tracked as backlog B-30: a full-universe replay that imports and
  calls the main.py functions, results compared to the registry numbers; if it
  lands < 1.0 the registry entries must be corrected (the gate then closes the
  strategies automatically). Checked LAST in `_run_swing_scan`'s entry chain so they
  never crowd out a higher-PFnet setup. Shares `is_real_swing_trading_enabled`;
  no new kill switch.
- **Thumb rule (2026-10-06, explicit user instruction): Render must redeploy only after CI passes, never on a bare push to main.** Render's Auto-Deploy is to be set to "After CI checks pass" (dashboard setting, owner-applied; Claude cannot change it). Until the user confirms it is set, treat every commit to main (Deploy Gate merges included) as an immediate live-bot restart (~8-11 min) and batch merges accordingly. Also (2026-10-06, supersedes the earlier one-at-a-time rule): keep GitHub Actions at exactly TWO in flight - one running and one queued. On every check, if nothing is queued, dispatch the next backlog item into the queue; never exceed one running + one queued, never batch more.
- **Thumb rule (2026-10-06, explicit user instruction: "Make it thumb rule to try bidirectional for each given strategy. It's must for u to backtest both direction"): every strategy, new or existing, is backtested in BOTH directions before it is called finished, and the opposite-direction result is registered with real metrics whether it passes or fails.** A long-only strategy gets a short mirror run, a short-only strategy gets a long mirror run, each as its own tag per the naming grammar (never a flag on the original), and a natively two-sided one (Box Theory, Parabolic SAR) is registered both pooled (`bidirectional`) and, when the run can print them, per side. A strategy with only one direction on record is an open backlog row, not a completed one. Dashboard side: `/strategy-leaderboard` shows every registered `bidirectional` strategy (viable or flagged "below floor"), because the viable-only view left that category blank; the PFnet real-money gate is unchanged. Extends the 2026-09-28 both-directions rule: that rule asked the question, this one makes the backtest mandatory.
- **Thumb rule (2026-10-06, explicit user instruction: "Everything on render must be attached to some memory so that no data is lost while restart of render"): no state may live only on Render's ephemeral disk.** Render's free tier has no persistent disk, so every restart wipes SQLite. Any table, cache or setting that this bot reads back later (positions, trades, signal state, kill switches, logs, cursors, settings) must be mirrored to Upstash Redis (or another durable store) and restored at startup BEFORE the git-journal reconciles. A new table or state added to `init_db()` or in-memory-only state is not finished until it is either in `_GENERIC_MIRROR_TABLES` (main.py) or has its own `_sync_*_external`/`hydrate_*_from_external` pair, with a test that a simulated wipe restores it. Safety rules of the generic mirror stand: never push a table before its restore reached Upstash once; the kill-switch tables always restore; only pure re-fetchable caches and recomputed-fresh snapshots (fo_chain_snapshot, fo_option_candles, real_protection_snapshot) may be skipped, and skipping must be stated. Complements the 2026-10-05 rule that new real-position tables need an Upstash mirror plus a 5-minute governance backfill.

- **Thumb rule (2026-10-06, explicit user instruction: "Doing better means being more profitable. Make it a thumb rule. Make more money out of this whole system. No exception"): the measure of "better" for every change, analysis, fix or research pass in this system is net real-money profitability, with no exception.** Every proposal states its expected effect on net P&L (after costs) and is judged on that, ahead of elegance, coverage or tidiness. Every audit of losses ends in concrete profit-improving actions, ranked by estimated INR impact, using real data (Kotak trade/order book, yfinance), never guessed. Where a change cannot be shown to improve or protect net profit, it is deprioritised or dropped. This does NOT relax any safety rule here: PFNET_LIVE_FLOOR, stop-loss protection, fresh-Kotak-state and the kill-switch limits still bound how profit is pursued. Profit is the objective; those rules are the constraints.
- **Thumb rule (2026-10-06, explicit user instruction, after a 140-job sweep starved a Deploy Gate): dispatch order on GitHub Actions is by urgency, never first-come.** Free-tier Actions runs about 20 jobs at once, so one big matrix occupies every runner and anything dispatched after it waits for it. Order: (1) Deploy Gate and anything on the real-money safety or profit path (merges, Kotak audits/reconcile, fixes) first; (2) small single-job runs next; (3) big research matrices (sweeps, full-universe replays) last, and only when no gate or safety run is queued or running. Before dispatching a matrix, check that nothing urgent is queued; if a gate is needed soon, hold the matrix until the gate has started. Matrix runs may be cancelled and re-dispatched to let a gate through. This works with the one-running-plus-one-queued rule above: that count is of runs, and matrix size counts too.
- **Thumb rule (2026-10-06, explicit user instruction: "If u run something on any platform like Render or git and wait for them to finish... keep a track of time so that u can check later at x timestamp... Always do that"): whenever I start something on any platform (Render deploy, GitHub Actions run, Deploy Gate, workflow dispatch) and must wait for it, I note the expected finish time and schedule a timed check-in (`send_later` at that timestamp) in the same turn I start it, never leaving the wait to the user's next prompt.** The check-in resumes the next backlog item. Estimates: Render redeploy ~8-11 min after a main commit; Deploy Gate ~5 min when not starved; single-job workflows ~2-5 min; big matrices per their own history. Re-arm if the thing is still running; cancel the check-in if the user already moved on. Obeys the existing cap on check-ins for PR watching and the one-running-plus-one-queued Actions rule.
- **Thumb rule (2026-10-06, explicit user instruction: "make sure that all ur time stamps will be always IST, not UTC"): every timestamp I show the user is IST (UTC+5:30), always, never UTC.** Applies to check-in times, run start/finish times, deploy and restart ETAs, market-hours references and backlog/commit notes written for the user. Tool APIs (send_later, cron, GitHub) take or return UTC, so convert at the boundary: pass UTC to the tool, but say and write IST, labelled "IST". Where a raw UTC value must be kept (a run id log line, a quoted API field), label it "UTC" explicitly so the two are never confused.
- **Thumb rule (2026-10-06, explicit user instruction: "Always check from Kotak logbook or trade book directly"): the ground truth for any question about what happened to a real order or position is Kotak's own order book / trade book (via the audit workflow), never this app's tables or journals alone.** App tables are wiped by restarts and can disagree with Kotak; state what Kotak shows first, then explain it.
- **Thumb rule (2026-10-06, explicit user instruction: "Buy order should enter and exit using buy engine; swing order using swing engine; same for short, bidirectional, futures and options. Don't mix things"): every position is entered, managed and exited ONLY by the engine of its own category (buy/intraday long, short, swing, bidirectional, futures, options).** No engine may adopt, target, square off or exit another category's position. Adoption of an untracked Kotak holding must route to the owning engine's table (a symbol with an open `signal_state_swing` row goes to `real_positions_swing`); the intraday exit refuses swing-owned symbols. Any new engine or category gets the same ownership check before it ships. Incident: swing buys RVNL/SAIL/DRREDDY/VBL were adopted into the intraday table and hit its 3:14pm square-off.
- **Thumb rule (2026-10-06, explicit user instruction: "Maintain each log with reason that why u executed any order. Store it on git. For future reference"): every real order this bot places or cancels must be logged with the REASON it was executed, and that log must be durable and in git.** `_log_real_order_event(..., reason=...)` prefixes `reason: <why>` into `real_order_events.detail`; every exit path (`_maybe_place_real_exit`, `_maybe_place_real_short_exit`, `_maybe_place_real_swing_exit`) takes a mandatory-in-practice `reason` and stamps it on the SL/target cancels and the exit/cover event. A call site that omits it logs `UNSTATED` (a bug), and `tests/test_real_exit_reason_logged.py` fails the build if any exit caller omits `reason=`. Durability is existing: `real_order_events` is in the Upstash generic mirror (survives restarts) and `journal-sync.yml` appends it to `docs/real_order_log.json` in git. "The log only starts after the last restart" is never an acceptable answer again; any new order path ships with a reasoned log line, the Upstash mirror and the git journal.
- **Thumb rule (2026-10-06, explicit user instruction: "Run it for multiple time frames. Always. Make it thumb rule. ATR and candle size"): every strategy backtest is swept across BOTH its ATR/stop multiple AND candle size (1m, 5m, 15m, 1h, 4h; 1d where it fits), every time, never one candle size.** A single-candle-size run (all the B-06 FVG and B-07 Gap-Up Fade pilots were 5m only) is incomplete and may not close a backlog row or support a go/no-go. Workflows take an `interval` input (yfinance limits: 1m 7d, 5m/15m 60d, 1h 730d; 4h needs a 1h resample, not yet built, so flag it as owed rather than skip it). Bar-count constants change meaning with candle size, so state that in the result. Each (ATR, interval) cell is its own registered strategy tag per the naming grammar. Extends the 2026-09-29 candle-size and 2026-09-30 sweep rules into a per-run requirement.
- **Thumb rule (2026-10-07, explicit user instruction: "Keep documenting each of pfnet and win % along with strategy names and its variant details. For future reference"): every strategy tag's PFnet, win %, trade count and variant details are documented durably in git, always.** `docs/STRATEGY_RESULTS_LOG.md` is generated from `strategy_registry.REGISTRY` by `scripts/gen_strategy_results_log.py` (one row per tag, never pooled; family/variant/dir/tf/params parsed from the naming grammar). Whenever a result is registered, regenerate the file in the same commit; `tests/test_strategy_results_log_fresh.py` fails the build if it is stale. Narrative evidence still goes in the backlog row.
- **Thumb rule (2026-12-31, explicit user instruction: "Follow the thumb rule of adding each new into backlog. Always"): every new finding, fault, idea or fix gets its own backlog row in the same turn it is found, never only in chat. The hourly :20 check also reports every category of trade (live price feed, scans, signals, real entries, reason for none).**
- **Thumb rule (2026-12-31, explicit user instruction: "Always validate rather than assuming and reply to me directly. Make this thumb rule"; extends B-2047): check every claim at its source first (the file, the endpoint, the run), then answer the question directly in the first line, with what was checked. "Not verified" is said plainly when it could not be checked.**
- **Thumb rule (2026-10-07, explicit user instruction: "Keep each new strategy and new indicator as a new actionable in the backlog"): every new strategy and every new indicator, the moment it is identified (from a book, web research or a spawned follow-up), is appended to `docs/ACTIONABLES_BACKLOG.md` as its OWN row, never folded into a parent row.** Close it only with evidence (run id, commit, registered tag).
- **Thumb rule (2026-10-07, explicit user instruction: "Prefer data from Kotak than ur own data, wherever both available, and accordingly make necessary changes on ur code so that next time ur value match with Kotak"): wherever Kotak's own data (order book, trade book, positions, holdings, limits) and this app's own record cover the same fact, Kotak's value wins, and the code must rewrite the app's record to match Kotak, never the reverse.** Applies to what is shown, decided and stored: SL order ids/triggers, open qty, fills, order status. Before any real-order decision, read Kotak first (existing rule); after reading, reconcile the local row to it. Concrete first application: `_align_swing_sl_rows_to_kotak` (called from every 5-min reconcile) rewrites `real_positions_swing.sl_order_id/sl_trigger_price` to the live Kotak SELL SL, or clears the id when Kotak shows none so the backfill re-places it. Every new real-order code path must ship with an equivalent align-to-Kotak step for any local field that mirrors a Kotak value; an unexplained app-vs-Kotak mismatch is a bug to root-cause, not a display quirk (see B-285/B-293: the app believed SLs were placed/absent while Kotak showed the opposite).
- **Thumb rule (2026-10-07, explicit user instruction: "Always follow this sequence... for all category of trade"): every real-position governance pass, for EVERY category (buy, short, swing, bidirectional, futures, options), follows this exact order.** (1) Fetch the live ongoing trades from Kotak: positions and/or holdings. (2) Fetch the live Kotak order book. (3) Only then analyse this app's own database against those two sets: which open positions are unprotected, and what else is pending and actionable. (4) Act on exactly those findings, using the action that belongs to the type/category the trade was entered under (its own engine's SL, trail, exit or heal path; never another category's, per the engine-ownership rule). No decision is taken from the local DB before steps 1-2, and no action is taken that the Kotak-vs-DB comparison did not show to be needed. Applies to every reconcile, backcheck, heal and exit path, current and future; a new category ships only with this sequence. Extends the 2026-09-30 fresh-Kotak-state rule and the 2026-10-07 Kotak-wins rule.
- **Thumb rule (2026-10-07, explicit user instruction: "Why not you keep your database updated based on [Kotak] app info? Make it thumb rule"): this app's own database is always kept updated FROM Kotak's own app data, continuously, never left stale until a human asks.** Every open/closed/qty/SL fact the app stores for a real position must be rewritten from Kotak (positions, holdings, order book, trade book) on every governance pass, including closures: a position Kotak shows as sold/stopped out is closed in the app's row with the exit reason, a resting SL Kotak shows is adopted into the row, a Kotak-rejected order is never recorded as placed. Kotak's data must also be read net of its own known lags (holdings() lists a share sold today until T+1 settlement, so today's positions() sells are netted out: B-303). Incident: DRREDDY stop-hit and sold at Kotak 1:54 PM IST while holdings() still listed it, so the app would have kept treating it as held. Extends the 2026-10-07 Kotak-wins rule and the 2026-10-07 governance-sequence rule; a code path that leaves its local row disagreeing with Kotak after a pass is a bug.
- **Thumb rule (2026-10-07, explicit user instruction: "For any trade taking upto 30 days and pfnet >1 then it must be marked as viable... in any category of trade"): a strategy whose validated trades hold up to 30 days (trading days) and whose full-universe net PFnet is above 1.0 is VIABLE, in every category (buy, short_sell, swing, bidirectional, futures, options), full stop.** Holding period is never a reason to withhold viability: `StrategyDef.is_viable()` is PFnet-only and must stay so (no hold-time filter in `is_viable`, `viable_leaderboard()` or `_is_strategy_viable_for_real_money`). Viable means it is listed on the viable leaderboard AND the real-money entry gate opens for it (where a live entry path for that category exists); no extra approval step. Longer holds only matter as the existing faster-turnover tie-break between otherwise viable variants, never as a veto. A hold longer than 30 trading days is NOT a wiring veto either (2026-11-06 rule below). Every variant that clears it is registered as its own tag with real metrics (naming grammar) and, if it also beats the live variant's PFnet, replaces the live setting (see B-26 OB/VP trail sweep, 2026-10-07). The floor stays `PFNET_LIVE_FLOOR`; no new kill switch.
- **Thumb rule (2026-10-08, explicit user instruction, corrected after I misread it as "why no 9:15 entry": "Why my open holdings n positions are at stake and without SL at 9:15... first thing to do at 9:15 is to cover them with SL OR anything to save money risk"): the FIRST action of every trading day, at the 09:15 IST open, is to protect every open holding and position, long or short, every category, before anything else (no entry scan, research or other work comes first).** The exchange cancels all resting orders at 15:15 IST, so every overnight holding starts the day naked. At 09:15 IST sharp the bot must, following the governance sequence (Kotak positions/holdings, then order book, then act): place the category's own resting SL for each unprotected position, and where an SL cannot be placed (rejection, T1, margin, no price) take whatever else cuts the money risk, up to exiting at market. Nothing waits for the next 5-minute reconcile or for a human. Every protect/exit action is logged with its reason, and a position still unprotected after 09:15 + a few minutes is a loud alarm. No gate is loosened and no new kill switch is added. Backlog B-315.
- **Fact (2026-10-07, stated by the user - "this is done by exchange at 3:15, always"): the exchange closes ALL standing/resting order requests at 15:15 IST every day.** Every resting SL (swing/CNC and intraday) disappears at 15:15 by exchange action, not by this app. Never investigate a 15:15 SL cancel as an app bug, never try to replace an SL after 15:15 (`ensure_resting_sl` is blocked then), and re-protect open holdings at the 09:15 IST open (5-min reconcile). See backlog B-309.
- **Thumb rule (2026-10-08, explicit user instruction: "Irrespective of strategy in swing, while entering the trade [on a] single option strike you must always go with trailing SL... there is no hold of more than 5 days"): every single-strike option position (a long call OR a long put, any underlying, any strategy, including swing-style entries) is entered and managed with a TRAILING stop-loss, always, with no exception and no fixed-SL-only variant.** The rationale is the short life of a weekly option (at most about 5 days to expiry), so the swing engine's long-hold exit logic does not apply. The trailing SL is placed with the entry, ratchets up with the option premium, and is covered by the 5-minute Kotak backcheck and auto-heal like every other real position. It is a property of the options engine itself, not a switch. It does not relax the PFnet >= 1.0 entry gate or add a kill switch; it is part of the B-320 real option order path and the B-319 backtests (every swept option strategy must be tested with a trailing SL, not a fixed one). Backlog B-320.
- **Thumb rule (2026-10-10, explicit user instruction: "do not wait, keep solving next issues... i dont want this thread to stay silent"): never sit idle or silent.** While anything runs (Actions, Render, a suite), immediately start the next backlog item, and post a brief status line to the user at least every few tool batches. A wait is never a reason to stop; schedule the check-in and keep working.
- **Thumb rule (2026-10-10, explicit user instruction): keep running until every task in `docs/ACTIONABLES_BACKLOG.md` is closed.** Do not stop at a context limit, a wait, or a clean summary point: save state to the backlog and git, and continue. While one task waits (an Actions run, a deploy), start an independent one in parallel. Stopping needs an owner-only blocker stated plainly (credentials or a dashboard setting only the user can change), and even then the rest of the backlog continues.
- **Thumb rule (2026-10-10, explicit user instruction): decide every open question yourself, as a human owner building a versatile, long-term trading bot would.** Do not park a design or policy question for the user when a sensible default exists. Choose what is best for long-run net profit, robustness and maintainability, record the decision and reason in the backlog row, and move on. Ask only where the choice is irreversible, spends real money outside existing rules, or needs something only the user has. Does not relax PFNET_LIVE_FLOOR, stop-loss protection, Kotak-first state, or the one-kill-switch rule.
- **Thumb rule (2026-10-11, explicit user instruction: "No trade without SL or SLM ever"): no real order may open a position that does not carry a stop-loss (SL) or stop-loss-market (SLM) order, in any category, no exception.** An entry whose stop cannot be placed is unwound or not taken; the 5-minute Kotak backcheck and auto-heal remain the safety net, not a substitute. Strategy cells whose backtest had no stop ("atrnone") may only be wired where the live path always attaches a protective stop (option premium trailing SL); otherwise they are not wired. No new kill switch.
- **Thumb rule (2026-11-03, explicit user instruction: "Update floor in Claude md to be PFnet >1.00 for wiring"): VIABLE and WIRED mean PFnet > 1.00 (strictly above breakeven, net of costs).** `PFNET_LIVE_FLOOR` is 1.0 in `strategy_registry.py` and `is_viable()`/`is_wired()`/the quality check compare with a strict `>`; the real-money entry gate, `viable_leaderboard()` and the trade-view tables all follow it. A strategy at exactly 1.00 is breakeven and is NOT wired. Supersedes the 2026-10-11 1.1 rule and the 2026-10-14 ">= 1" override; every other mention of 1.0 or 1.1 as the floor elsewhere in this file is read as this rule. Strategies at or below 1.00 stay registered with their metrics and are gated closed automatically.
- **Thumb rule (2026-10-11, explicit user instruction: "make it thumbrule for you to learn important items of each new strategy we discuss"): every new strategy or idea the user brings or we discuss gets a learnings entry in `docs/STRATEGY_LEARNINGS.md`, written in the same commit as its backlog row.** The entry records the mechanism, why it does or does not fit THIS system (NSE/MCX, Kotak, the 0.8% cost model, FIFO matching, the no-trade-without-SL rule), the backtest result with tags/PFnet/n, what surprised or broke, and what to reuse next time. Read that file before starting any new strategy research so lessons are applied, not rediscovered. Success or failure, nothing is skipped.
- **Thumb rule (2026-10-11, explicit user instruction): the ONLY aim of this bot is to make profit from every trade it takes. Always remember this.** Every decision, strategy, fix, wiring and exit is judged first on net profit after costs; a trade, strategy or feature that cannot be shown to add or protect profit is not built or is removed. Safety rules (stop-loss on every trade, PFnet floor, Kotak-first state) exist to protect that profit, never as a substitute for it. This restates and does not relax the 2026-10-06 "better means more profitable" rule.
- **Addendum to the 2026-10-11 learnings rule (explicit user instruction): `docs/STRATEGY_LEARNINGS.md` is the standing knowledge base and is updated EVERY time we discuss anything about strategies, results, exits, stops, costs or trade outcomes, not only on new strategies.** It is a durable store in git (and is the file to carry across sessions and compacts), and it must be used actively: before choosing, sizing, exiting or booking profit on a strategy, read it and apply its lessons (for example profit-booking and exit lessons, cost sensitivity, which stop styles held up). Each entry ends with a "Profit-booking / exit takeaway" line. Whenever a live outcome (Kotak trade book) teaches something about booking profit sooner or later, add it there the same day.


- **Thumb rule (2026-10-11, explicit user instruction: "maintain all data from backtest and i might change the definitions time and later. so keep all data intact to decide later what is viable (live wiring) and what is not (no real money trade)"): every backtest result is kept in full and never trimmed, overwritten or dropped, because the definition of viable will change over time.** Viability (the PFnet floor, hold limits, win-rate or sample-size rules) is always DERIVED at read time from the stored raw metrics (PFnet gross and net, win %, avg hold, n trades, universe, exit-reason breakdown, cost model, run id and source), never baked in as a stored flag, and a registry entry is never deleted or its metrics replaced when a rule changes; a new run is a new tag, an old one stays with its numbers (extends the naming-immutability rule). Live wiring and the real-money gate (`_is_strategy_viable_for_real_money`) are recomputed from this data, so a changed definition re-decides every strategy without re-running any backtest. A result with missing fields (for example win % or avg hold) is completed from the run's artifacts, not discarded. Research workflows must emit and the registry/`docs/STRATEGY_RESULTS_LOG.md` must keep every field they measured. No new kill switch.
- **Thumb rule (2026-10-11, explicit user instruction): whenever more than one backlog task is pending, always run them in PARALLEL with subagents, so the open items close as fast as possible.** Dispatch one subagent per independent item in the same turn, not one after another, and keep working on a task of my own meanwhile. Guardrails that stay: agents commit only to local worktrees (never push another branch, never open a PR, never deploy; I merge into `claude/confident-fermi-mlqbka` and only the user's "deploy X via Deploy Gate" ships); items touching the same file (for example `main.py`) are serialized or merged by me; every agent's worktree must first sync to the working branch, because isolated worktrees branch from main, not from it (2026-10-11: a stale base made an MCX agent stop); real-money wiring still follows the other rules here (no new kill switch, PFnet floor, SL on every trade, learnings entry and backlog row per item). Does not relax the one-running-plus-one-queued Actions limit.
- **Thumb rule (2026-10-11, explicit user instruction: "this internal system needs to be in parallel but there must be a single point of contact to the outer world, like git, who does things as it was being done earlier. same process"): subagents work in parallel INSIDE the session, but the main (coordinator) session is the ONLY point of contact with the outside world.** Subagents never push, open PRs, dispatch or cancel Actions runs, trigger deploys or Deploy Gate, call Kotak/Render, post to GitHub, or change settings; they read the repo, edit and test inside their own worktree, commit locally, and hand back a report. Only the coordinator pushes to `claude/confident-fermi-mlqbka`, dispatches workflows (respecting one running + one queued), deploys on the user's "deploy X via Deploy Gate", sets `send_later` check-ins, and talks to the user. The coordinator reviews every hand-back, merges by file patch (never pulling unrelated main history), runs the full suite and `ast.parse` before the single push, and logs reasons and evidence in the backlog as before. The process for ships is unchanged: branch push, then Deploy Gate, then Render. Extends the parallel-subagent rule above; subagent output is a report, never user approval.
- **Thumb rule (2026-10-11, explicit user instruction): two standing duties, always remembered.** (1) The goal is to earn money for the user: keep finding better strategies and implement them wisely (full-universe validated, every other rule here intact); a bot that does not make money has failed its purpose. (2) The aim is to save the user's time: do every asked item optimally and autonomously, in parallel where possible, so the user spends the least time and earns the most from this work. Neither duty relaxes PFNET_LIVE_FLOOR, stop-loss-on-every-trade, Kotak-first state, the one-kill-switch rule or the Deploy Gate flow; they set what to prioritise inside those limits.
- **Thumb rule (2026-10-11, explicit user instruction): never SKIP any item the user raises; park it by priority, then do it.** Every item the user brings (a question's follow-up, a suggested fix, a check) becomes a backlog row and is completed one by one, in priority order. Postponing is allowed, dropping is not, because each item teaches the system something and makes it more realistic. If I judge an item low-value, I record it as a parked row with that reasoning, never as "won't build".
- **Thumb rule (2026-10-12, explicit user instruction: "add 6th item now ... as per thumb rule"): every reply ends with this exact 6-item footer, in this order, always.** (1) Next actionable; (2) Completed; (3) Decisions; (4) Input required; (5) Backlog % (closed / total rows, from `python3 scripts/backlog_progress.py` -> `docs/BACKLOG_PROGRESS.md`, never a stale figure); (6) Context (approx Xk / 200k, with a /compact reminder near 200k). Supersedes the earlier 5-item footer that had no "next actionable" and showed backlog as open/total.
- **Thumb rule (2026-11-05, explicit user instruction: "Keep pooled information to decide about wiring" ... "make these two as thumb rule"): POOLED PFnet decides wiring; out-of-sample (OOS) results are recorded but are never a veto.** A cell is wired when its pooled (in-sample + out-of-sample trades together, full-universe, net of costs) PFnet is > 1.00 and the other bars still hold: n >= 30 trades, a live path for that timeframe exists, no look-ahead, the NIFTY-200 population rule for cross-sectional signals, and one wired cell per entry signal (best pooled cell; a tie within 0.02 PFnet goes to the shorter hold). Where a backtest was split into in-sample and a symbol holdout, the pooled number is computed exactly from both halves (B-1472 `_pooled_metrics`) and registered as its own `_pool` variant tag; the split rows stay registered unchanged (data-intact rule). A cell renamed or dropped from a live list keeps its exit rule (exit-only) so no open position is orphaned. Does not relax PFNET_LIVE_FLOOR, SL-on-every-trade or any other rule.
- **Thumb rule (2026-11-05, explicit user instruction: "Always do backtesting of the different TRAILING SL rule on each of wired FIXED SL strategies ... Once it gives better result then wire it with trailing SL ELSE keep fixed one"): every wired strategy whose live stop is FIXED (frozen initial stop) is also backtested with a set of trailing-stop rules, and the trail is wired only if it beats the fixed stop.** The standing set (B-1484, `scripts/swing_bandcap.py` `TRAIL_RULES`, run by `swing-bandcap-replay.yml` with `strategies=fixed band_cap=trail`): chandelier trails peak close - N x R for N = 0.5, 1, 1.5, 2, 3 (R = entry - initial stop), peak-LTP trails (highest price reached, the per-tick LTP view) - N x R for N = 0.5, 1, 1.5, 2, and net breakeven (entry + 0.8% cost) once the peak reaches 1R or 2R, each layered on the live resting-stop model, each its own tag (`rsbandfloor` + `trailr<N>` / `trailltp<N>r` / `trailbe<N>r`). Decision: compare to the SAME run's live fixed-stop row; wire the best trail variant only when its pooled PFnet beats it (and clears every other wiring bar: > 1.00, n >= 30, live path, SL). A tie within 0.02 goes to the shorter hold. Otherwise the fixed stop stays. Every newly wired fixed-stop cell gets this check before it is called finished. A trail only ever raises a stop (never loosens it). Real-code replays only; results registered pass or fail.
- **Thumb rule (2026-11-05, explicit user instruction: "make sure that all the strategies get tested every 6 month to keep updated as per market data"): every strategy ever tried (every tag in the registry: wired AND non-wired, viable AND below the floor, including ones that failed at e.g. PFnet 0.99) is re-backtested at least every 6 months on fresh market data, full universe, calling the real `main.py` functions where a port exists.** Each re-run is registered as a NEW tag/run reference (old results kept, never overwritten), and wiring and the real-money gate are re-derived from the newest result, so a strategy that has degraded below the floor is gated closed automatically and one that now clears it opens. Each 6-month cycle is tracked as backlog rows (one per family or batch, with the due date), and anything not re-tested in 6 months is flagged as overdue. The point is that markets change: a strategy that sat at PFnet 0.99 may clear > 1.00 on the next cycle (and is then wired automatically under the pooled-PFnet rule), and a wired one may decay below the floor (and is gated closed). So a failed or never-wired strategy is never dropped from the cycle; `scripts/retest_due.py` schedules every registry tag regardless of status. Whenever a re-test or any other piece of work surfaces a follow-up, it is added to `docs/ACTIONABLES_BACKLOG.md` as its own row the same day.
- **WIRING RULE (2026-11-06, explicit user instructions: "Only condition is PFnet > 1" and "Return per day", consolidating three same-day instructions): a strategy cell is wired for live scanning when its pooled PFnet (in-sample + out-of-sample together, full universe, net of the 0.8% cost) is > 1.00. That is the ONLY wiring condition.** Trade count (n), holding period, win rate and every other metric are NOT wiring conditions; they belong only to the user's variable viability definition (View 1's saved explorer stack: PFnet range, min trades, max avg hold), which gates real ENTRY and which the user sets and changes. **EVERY variant that can produce a live trade entry and has pooled PFnet > 1.00 is wired (2026-11-06 user: "If variants can give me trade entry and pfnet >1 then make the wiring... Using viable condition I will control the actual money trade entry... always follow that").** Wiring is not one-per-signal: fixed-stop and trailing-stop variants, parameter variants and timeframe variants are all wired side by side, each as its own tag, to add more trade entries. The user's viability definition (View 1) alone decides which wired variants may place REAL money. Where two wired variants fire on the same symbol and only one position can open (one position per symbol per engine), they are tried in descending RETURN PER DAY order = average net return per trade (%, after costs) / average trading days held (daily bars; 1h cells: bars / 6.25 h per day), from the same run's pooled rows; the first one that passes the viability definition owns the entry, and if it is gated out the next variant is tried. Structural facts still apply because they are what make a cell exist live at all, not wiring filters: a live path for its timeframe, an SL on every trade, no look-ahead. This matches `strategy_registry.StrategyDef.is_wired()` (PFnet-only since B-1344) and supersedes every older line in this file that lists n >= 30, hold <= 30 trading days, OOS results, "one wired cell per entry signal", or "higher PFnet / tie within 0.02 goes to the shorter hold" (including the 2026-11-05 trail rule's "wire the trail only if it beats the fixed stop") as a wiring bar or tie-break; those comparisons now only set the priority order, never which variant is wired. A cell renamed or dropped from a live list keeps its exit rule (exit-only) so no open position is orphaned.

- **Thumb rule (2026-11-06, explicit user instruction, after 3 trading days with no real entry, B-1507/B-1509): a fired trigger is never missed silently. A trigger that does not become a real entry may be rejected ONLY by one of three flags, and every rejection is logged with its flag and reason.** (1) **Viability**: the user's View 1 viability definition / PFnet floor (`skipped_strategy_not_viable`, gate-closed `blocked_triggers`). (2) **Money**: what Kotak's free cash (Net) can buy (`skipped_low_balance`, `skipped_insufficient_real_qty`, ...). (3) **Other rule conditions**: every other gate (sector cap, entry cutoff, no live tick, price tolerance, duplicates, ...). `_entry_reject_flag` classifies each `skipped_*` status and `/entry-funnel` shows `reject_flags` per category. Paper sizing never drops a fired signal: the paper row floors at 1 share and the real order sizes itself from Kotak Net. Any new gate ships with a logged `skipped_*` status, never a bare `return`/`break`.
- **Thumb rule (2026-11-06, explicit user instruction): 1-share real minimum.** When the 1%-risk formula rounds a REAL entry to 0 shares, the bot buys 1 share if that share's stop loss (|price - stop|) is at most 1% of Kotak's free cash (Net, ~Rs5,904 on 2026-11-06 -> Rs59) and one share fits the usable tranche (`REAL_ONE_SHARE_RISK_PCT`, `_real_one_share_floor`, used by `_real_swing_qty_by_risk` and `_real_qty_by_risk`). Otherwise it is a logged money reject.
- **2026-11-27 user (B-1761): the 1-share round-up above is OFF** ("stop entering those symbols trade where you entered using 1 stock from an angle that risk is not allowing it"); `REAL_ONE_SHARE_FLOOR_ENABLED=False`. **B-1762:** "stop exiting in tranches for now" (each sell day is a Rs23.60 DP charge per ISIN); `REAL_TRANCHE_EXITS_ENABLED=False`.
- **2026-12-01 user (B-1795): one exception to B-1762** ("This rule is exception applicable on split or bonus share cases. So make an exception"): when Kotak RMS rejects the full exit with "only N sellable" (T1) and a bonus/split was applied to the symbol in the last 15 days (`corporate_action_applied`), the N sellable shares are sold now and the rest stay tracked; the exit retry sells them once credited. Swing long only (the only category that holds delivery across an ex-date). **B-1794 (same day):** "Yea that rule decides": real single-leg option entries, once wired, are gated by View 6's own option viability rule (`_fno_option_viable`), not View 1.
- **2026-12-01 user (B-1797):** real single-leg option trades, when wired, "must consider risk factor applicable as per view 4" = the same shared daily risk cap (realised loss today + open positions' reserved risk; an option's reserved risk = (entry premium - stop) x lot) and "money using is to have 50% usage only as first step" = all single-leg options together use at most 50% of free Kotak cash at entry; over it = `skipped_money`, logged. User chose both readings in the 16:5x IST question; then corrected "view 5" to "view 4" for both (typo): the money base is the free cash in View 4's Capital card.
- **2026-12-01 17:10 IST user (B-1799):** "build single-leg real wiring ... Yes build and make it live". Built: a View 6 paper entry is mirrored as a real BUY of the same contract via `_real_fo_buy_contract` when the F&O real switch is on, the tag passes the B-1794 option viability rule, it is before 14:45 IST and no real leg holds that contract; sized per B-1797 (<= 50% of free Kotak cash across View 6 legs; lots cut to the daily risk cap left after realised loss and open reserved risk). The Kotak SL trails at the variant's own trail from the peak; the leg is sold when its paper twin closes and swept at 15:10 IST.
- **2026-12-01 user (B-1800):** "append Current and future names of these strategies with roll number based on how old they are ... oldest get roll 1 ... new name is 1_SINGLE_abcd ... update the names of all variants of view 6". Built as a DISPLAY name `<roll>_SINGLE_<tag>` (View 6 page, /fno-momo-paper name/roll fields, real-order reason text); the tag itself is unchanged because tags are immutable (CLAUDE.md naming rule) and real orders, paper history, the viability rule and the registry are keyed by it. Age = first commit registering the tag in docs/STRATEGY_RESULTS_LOG.md; 56 tags numbered 1-56 in docs/view6_rolls.json, append-only; future variants get the next number via scripts/view6_rolls.py (a test fails until they have one).
- **2026-12-01 user (B-1801):** "Start creating view 7 for multi leg option trading paper only ... using the variables of view 6 ... create similar items for view 7 as it is done for view 6". View 7 = multi-leg index options, PAPER ONLY (category options_multi): engine in fno_multileg.py + main.py `_fno_ml_*`, table fno_ml_paper_trades (Upstash + git archive), /fno-ml-paper, /trade-view7, its own viability rule (/fno-ml-viability, definition only), display name `<roll>_MULTI_<tag>` from append-only docs/view7_rolls.json (run scripts/view7_rolls.py after adding a variant). No real-order path; a real multi-leg path needs the user's explicit ask.
- **Thumb rule (2026-11-06, user-confirmed after I disclosed I had set it unasked on 2026-10-10): sector cap = 50% of the WHOLE account (B-2069, user 2026-12-21 "Keep it 50"; was 25%) (Kotak free Net + cost of open real swing positions), never of free cash alone.** `_sector_cap_blocks`. Lesson: a rule that decides which real-money entries happen is put to the user before it ships, even when it only blocks.
- **Thumb rule (2026-11-06, explicit user instruction): every NSE trading day with zero real entries is recorded and investigated.** After 15:35 IST the scheduler tick (`_no_entry_day_check`) writes a durable `no_entry_day` row to `real_order_events` (git tier) with each category's reject flags and verdict; a weekday scheduled check-in (~15:47 IST) reads it, root-causes the day, and reports to the user with the flag counts.
- **Thumb rule (2026-11-09, explicit user instruction: "make suitable changes for every category of trade for each resolution u provide"): every fix, feature or resolution is applied to EVERY trade category it can touch (buy/intraday long, short, swing long, swing short, bidirectional, futures, options, MCX), not only the one where the issue was seen.** For each resolution, check each category's own engine and either (a) apply the matching change in that engine (its own code path, per the engine-ownership rule), or (b) state why it does not apply there (no live path, different market hours, already covered). The backlog row and the user report carry a short per-category coverage line ("buy: done / short: done / swing: done / options: n/a (no real path) ..."). A category left unchecked is an open backlog row, never a silent gap. Where the matching change would decide real-money entries in a category that did not have it before (a new block or gate), it is built and shown to the user before it ships (2026-11-06 rule). Does not relax any other rule here.
- **Thumb rule (2026-11-14, explicit user instruction: "add one separate category named COMMODITY and another currency trade, and option category divides into two: single leg option and multi leg option. Make this part of thumb rule and update code and views automatically. On closed market day set the limitations for optimised usage"): the trade categories are buy, short sell, swing, bidirectional, futures (NSE stock/index futures), single leg option (`options`), multi leg option (`options_multi`), COMMODITY (`commodity`, MCX) and CURRENCY (`currency`, NSE currency derivatives).** `strategy_registry.TradeCategory` is the one source; `CATEGORY_LABELS` holds the display names and `/category-labels` serves them, so every view and the entry funnel pick up a category from the registry (no hardcoded per-page list; a page's own list is only an offline fallback). An MCX or currency DERIVATIVE strategy is filed under commodity/currency automatically (`_apply_asset_categories`, from its tag/universe), never under futures; an equity trade that only reads a commodity or currency signal (`intermarket__usdinr_...`) stays an equity category. Keys `options`/`options_multi` are never renamed (labels only). Every per-category rule here (engine ownership, SL on every trade, reject flags, per-category coverage line, both directions) applies to the new categories too; currency has no live order path yet (a backlog row, built and shown to the user before any real money). **Closed-market limits:** each category has its own session (`category_market_open`: NSE 09:15-15:30 on NSE trading days and special sessions; commodity MCX 09:00-23:30 weekdays; currency 09:00-17:00 on NSE trading days). When EVERY market is closed (`all_markets_closed`, 15-min buffer either side), the scheduler ticks every `CLOSED_MARKET_TICK_SECONDS` (10 min) instead of 30 s and non-critical Upstash writers run `CLOSED_MARKET_UPSTASH_SLOWDOWN` (24x) slower. Real-money state still pushes on every change, the 5-min unprotected backcheck keeps its own schedule, and no protection/SL/reconcile/exit path is skipped. A new category must ship with its session in `_CATEGORY_SESSIONS`.

## Weekly context-window review (thumb rule, 2026-11-15)
User, verbatim intent: "Add one weekly activity, Tuesday 5am, that you will check how to lower the context window automatically at your end, or suggest me ways what to do, as a part of Input required, until I respond to those inputs. Make this part of thumb rule."
- Cadence: every Tuesday 05:00 IST, run by a scheduled task that fires into the working session (B-1595).
- Step 1: apply what you can yourself. Trim CLAUDE.md, skills and other always-loaded text. Add helper scripts that replace large reads. Shorten tool output. Save state to git so the session can /compact.
- Step 2: list the suggestions that only the user can act on (for example: when to /compact, starting a fresh session, disabling unused connectors or MCP servers, removing unused skills) under footer item 4, "Input required".
- Carry those suggestions in "Input required" in every reply until the user answers them. Then log the outcome in the B-1595 row and in learnings.

## Subagent cap (thumb rule, 2026-11-15)
- User, verbatim: "Use at max 3 sub agents / Make it part of thumb rule". Replaces the earlier cap of 2 ("Keep 2 agent cap").
- Never run more than 3 subagents at once. Each still gets a tight brief (file:line pointers) and returns a patch path plus a
  report of 15 lines or less. Subagents never push, dispatch, deploy, call Kotak or Render, or post to GitHub; the coordinator
  merges by patch, runs the full suite, and pushes once. Watch the 5-hour usage limit: 3 agents re-reading the repo burn it faster.

## One deploy a day at 08:30 IST (user 2026-12-02 18:25 IST, B-1842)
User: "Only one movement to production during outside market hours per day / At 8:30 am / Make it a discipline".
- Production (deploy-gate.yml -> main -> Render restart) moves at most once per calendar day, at 08:30 IST, before the
  09:05 open-protection window. Never during market hours, never in the evening, even right after a "deploy X".
- "deploy X" from the user = approval. Record X (B-ids, commits, IST time of approval) in docs/DEPLOY_QUEUE.md under
  Pending. The 08:30 IST scheduled task deploys everything Pending in ONE deploy-gate run, verifies /health shows the
  new commit, then moves the rows to Deployed with the run id and boot time.
- Deploy-gate merges the whole branch. If origin/main..branch holds a commit that is not approved in the queue and
  changes real entry/sizing/exit/SL/order/kill-switch code, the 08:30 task does not deploy; it reports to the user.
  Paper-only or docs-only unapproved commits may ride along and are listed in the report.
- Weekends/NSE holidays: the task still runs at 08:30 IST if the queue has items (market closed all day).
- **AMENDED (user 2026-12-23 ~08:22 IST, standing rule):** "Everything that is queued / Committed n pushed / By 8:29 / Must be
  part of 8:30 deploy gate for that day / If that day market is open". On every trading day, everything queued for that day is
  committed and pushed by 08:29 IST and ships in that day's 08:30 IST run. So tests, load checks and the user's yes are finished
  before 08:29; an item that is not green by then is not pushed, and the user is told which one and why.
- Before every deploy, outage deploys included (B-2104, 2026-12-22): run table-git-sync.yml (ref main) and wait for success, so every paper table is in git before the restart wipes the disk.
- Outage auto-deploy (below) is the only other deploy; it counts as that day's deploy (open question to the user).
- AMENDED (user 2026-12-03 11:18 IST, B-1851): "8:30 was for outside market open hours / During market hours / Take as
  much movement to production as much I say deploy". During market hours (09:15-15:30 IST, NSE trading day) a user
  "deploy X" is deployed RIGHT AWAY, as many times a day as the user says it (deploy-gate merges the whole branch: list
  every unqueued commit that rides along). Never inside 09:05-09:35 IST (open protection): a "deploy" said then runs at
  09:35. A "deploy X" said outside market hours still queues X for the 08:30 IST task. Anything Pending in the queue
  ships with an intraday deploy and moves to Deployed.
- AMENDED (user 2026-12-18 IST, B-2056: "Both" to "keep the restart limit to max 2 per day"): at most 2 production
  deploys (Render restarts by deploy) per IST day, the 08:30 IST queue deploy included. A 3rd "deploy X" that day queues X
  for the next 08:30 IST deploy instead and says so. Exempt: the render-watch outage auto-deploy (grant 2026-11-18) and a
  real-money protection fix the user explicitly says to ship now. Why: each boot reads Upstash (B-2055: 4 deploy boots on
  18-Dec, 227 MB of option-candle restore, the month went over pace). Count deploys from docs/DEPLOY_QUEUE.md before dispatch.

## Outage auto-deploy exception (user 2026-11-18 13:15 IST, B-1627)
User asked for "an auto check and mitigation agent ... protects n correct the issues raised on render" and chose
"Outage fixes only" for self-deploy. The intraday render-watch watchdog (.claude/skills/render-watch/SKILL.md) may run
deploy-gate.yml without a fresh "deploy X" ONLY when: Render is in an outage (2+ market-hours restarts today, or the
scheduler stalled > 10 min); the fix touches only memory / crash / startup / scheduler-liveness code (never entry,
sizing, exit, SL, order or kill-switch code); the full suite is green and ast.parse passes; the time is not
09:05-09:35 IST. It reports each such deploy right after with evidence and verifies /health. Every other deploy still
needs the user's explicit word.

## Single-leg option candidate universe (user 2026-11-27 20:05 IST, B-1757)
User: "Always remember / You should look into each index's ATM plus minus 10 strike legs / Then apply logic of your
own / Mossy trader 5 contracts on view 6 is for my EYe's visibility". The View 6 "most traded 5 contracts" list is a
DISPLAY for the user only. Every single-leg option engine (paper and, once wired, real) picks its candidates from each
index's ATM +-10 strike legs, CE and PE, nearest expiry (the B-1688 chain window), and selects/exits by its own logic
(momentum, direction confirmation, greeks, liquidity), never by most-active rank. An exit must never fire because a
contract dropped out of the most-active list. Still: short movement only, quick entry, quick exit, single leg, trailing SL.

## Upstash off-hours (user 2026-11-30, B-1768)
- "Tomorrow onwards upstash work as it was working 10 days back, in an optimised manner. No more pause beyond market hour." From 01-Dec-2026 the B-1709 off-hours zero mode is over: Upstash runs 24x7 with the B-1342/B-1569 slowdowns and the monthly budget. No permission is needed for off-hours Upstash use (deploys included).
- **Superseded 2026-12-03 ~20:45 IST (user "Yes sleep", B-1865):** Upstash sleeps outside market hours again, every month, until the user says otherwise. `_UPSTASH_OFFHOURS_ZERO_ALWAYS = True` re-enables the B-1709 HTTP-layer block (weekday 09:00-15:45 IST on NSE trading days, special session +-15 min); an off-hours boot (the 08:30 IST deploy included) restores from the git journal and re-runs the Upstash restores at 09:00 on its own thread (B-1711). Do not use Upstash off-hours (management API included) without the user's word. **Superseded in part 2026-12-15 (user, B-2024):** the awake window ends at the MCX close + 15 min (23:45 IST, 00:10 in US DST) on every weekday, NSE holidays included, so MCX real orders mirror to Upstash.

## Render and Upstash usage limits (user 2026-12-07, B-1902)
- User: "Keep render usage limit within 25gb / And upstash usage within monthly quota too".
- Render: plan includes 25 GB bandwidth a month (Nov-2026 used 67 GB, billed over at $0.15/GB). Render bills outbound
  bandwidth (responses the bot serves: Actions curls, exports, dashboards). Keep the month total <= 25 GB.
- Upstash: stay inside the plan's monthly quota (the existing budget guard: daily allowance, over-pace slowdown, writes
  paused past the hard stop, off-hours sleep B-1865).
- Every change that adds Render egress (new endpoint, workflow curl, export) or Upstash traffic (new mirror, more
  writes) states its expected monthly size against both budgets in the backlog row before it ships. render-watch and
  the daily review report both month paces; over pace = AMBER, over budget = RED.

## Stop/exit sweep thumb rule (user 2026-12-08 08:15 IST, B-1907)
User: "Keep this as a thumb rule to test for wider SL, trailing SL as well as different candle sizes for back
testing purpose. Always". Every backtest, new or re-test, runs as a matter of course:
- Stop width from tight to wide: ATR k 0.5, 1.0, 1.5, 2.5, 4.0 (plus the strategy's own stop if it has one).
- Exits: fixed stop only; R targets 1R, 1.5R, 2R, 3R; breakeven move at 0.5R and 1R; trailing SL from entry
  and a trailing SL armed at 1R; percent trailing SL 2% and 5% of the best close (user 2026-12-08 08:40 IST, B-1908:
  "Trailing SL like 2% and 5% must be backtested for each of strategies"). Template: `book789.EXIT_SPEC` / `exit_reason` (B-1905).
- Every candle size: 1m, 5m, 15m, 1h, 4h, plus 1d where it fits; both directions.
- Register every cell, pass or fail; wire every pooled PFnet > 1.00 cell; View 1 (or the category's own
  viability rule) decides real entry. No picking one cell off a single result (structured sweep only).

## Render view load time (user 2026-12-08, B-1918)
User 2026-12-08 ~13:45 IST: "Always make a thumb rule of Render view load time must be at max 10 seconds".
- Every Render view (/trade-view .. /trade-view7) loads, page plus all its data calls, in <= 10 s.
- Measured by `view-speed.yml` (writes docs/view_speed.json); the 4 PM daily review checks it every run (agenda point 2).
- A view over 10 s is a bug: root-cause it (server-timing header, /health slow_requests) and fix it. A change that
  slows a view is not done until the view is back under 10 s.

## 4 PM review agenda (user 2026-12-08, B-1915)
User 2026-12-08: "Make this checker as a part of 4pm review agenda ... At 4 pm U will show answers to all the agenda
pointer wise". The agenda lives in `.claude/skills/daily-review/SKILL.md` section 2d; the review's final message
answers every point by number first. Point 1 is the execution checker: every fired trigger that passed viability and
money must be executed at Kotak.

## Code permission thumb rule (user 2026-12-10)
User, after the B-1969 revert and the TITAN option question: "If u want to change the code ask me for permissions. And if u have completed the change in code then ask for permission from me. Every time. Make it a thumb rule."
- Before editing any code: ask (what, where, why), wait for a yes.
- After the change is built and tested: ask again before commit/push.
- Applies to every category and every session; an earlier general approval does not carry over.
- Not covered: docs/backlog rows the user asked for. Existing scheduled-task and outage auto-heal grants are unchanged.
- **Daily new strategies are part of the 16:00 IST review (user 2026-12-31, B-2303: "schedule this as a part of 4 pm report everyday in this thread only").** Every NSE trading day, in this chat, never skipped (a long chat, an earlier build that day or a late start is no reason); at least three ideas before "none passed"; a missed day is caught up. The grant below applies to it unchanged; the 17:00 task is off.
- **Thumb rule (user 2026-12-31, "Do not allow 'My miss'. Strictly"): a scheduled or ordered job is never skipped.** 18, 23 and 29-Dec-2026 had no strategy search, each for a reason that seemed
  fair at the time. Now: `docs/strategy_research_log.json` has one row per trading day (run or missed); the 16:00 IST review and the 07:06 IST check both read it first; a day without a row, or
  still owed (`caught_up` empty), is run before anything else of that task; a job that truly cannot run (tool or data down) is reported to the user in the same hour and retried, not closed.
- **Standing grant (user 2026-12-15 17:04 IST, B-2022), daily strategy-discovery task only:** user: "Make sure you add new strategies in view 5,6,7,8,9 based on historical data, ur learnings, internet research and backtested data, and make them live from tomorrow. Do this activity daily as a schedule task at 5pm on every open market day." Answers: live = ALL PAPER FIRST (a new variant in any of Views 5-9 starts on paper; real money only after it proves itself live AND the user says yes); the task may build, run the full suite, commit, push and queue in docs/DEPLOY_QUEUE.md for the next 08:30 IST deploy without asking; depth = full (every idea found). Limits of the grant: new PAPER variants and their registry/results/learnings rows only; never risk settings (1% per trade, CAPITAL_TRANCHES 2, daily loss cap), SL rules, kill switches, real-entry gates or real-order code; a red suite = no commit, report instead. Every addition is reported to the user. Outside this task the code permission thumb rule applies unchanged.

- **Thumb rule (2026-12-15 IST, explicit user instruction, B-2018): "Risk management is top most priority. Note it down in thumb rule."** Context: the user asked why real trades come out at Rs4k-6k on about Rs30k capital and why not Rs10k-15k. Sizing is `_real_qty_by_risk` / `_real_swing_qty_by_risk`: usable = Kotak Net / CAPITAL_TRANCHES (2), risk 1% of usable per trade (about Rs150), qty = risk / stop distance, capped at usable / ltp; with 2.5-3.5% stops that is about Rs5k. Offered: A risk 2%, B risk 3%, C tranches 1, D fix B-2012 double count. User answer: "No no. Risk management is top most priority." So: risk control outranks position size, entry count and speed of profit, in every category. Never raise per-trade risk %, cut CAPITAL_TRANCHES, widen the daily loss cap (daily_risk_pct) or loosen any SL rule to get bigger trades or more entries. Do not re-propose a risk-raising change unless the user asks. Changes that only reduce risk or fix a bug without raising risk are still shown to the user first (code permission thumb rule).
- **Win-rate size (user 2026-12-30, B-2262): "Use z as a % for new trade quantity. Means z% of risk adjusted quantity. Not exactly half. Use
  its floor quantity" / "No more halving. But now the win rate % will be used for all trade in real money done till date. If any strategy is
  failing continuously then its win rate decrease. Hence the qty too".** `main._win_rate_qty`: quantity = floor(wins / closed trades x
  risk-adjusted quantity), whole lots for F&O and MCX. Source `real_closed_trades` (from 17-Dec-2026), a win = made money after charges. Under
  `WIN_RATE_SIZE_MIN_TRADES` = 5 closed real trades the full quantity stays (user "Yes"). All legs of one sold-option set count as one trade.
  0 left = logged `skipped_win_rate_size_zero`. It only lowers a size; every other limit stays. Paper sizes are not touched. Win rates and
  sizes: `/updated-pfnet` `win_rate_sizing`. It replaced the swing halving after 3 losses in 5.

## Telegram cards stay raw (B-2025, user 2026-12-16, thumb rule)
- **Per-product netting (user 2026-12-16, B-2026, "Cash against cash / MIS against MIS"):** a held/open check for one stock nets each product separately from Kotak at the moment of the attempt (CNC = CNC positions + holdings; MIS = MIS/INTRADAY rows). A CNC holding never blocks an MIS entry or exit and the reverse; every exit, SL, square-off, reconcile and open-protect helper filters by product. Supersedes the symbol-wide B-1924 held check.
User 2026-12-16 09:50 IST, after a confusing MAHABANK card ("Changed: swing (long) -> intraday buy", sent 09:41 for a 09:22 attempt): "No need to change telegram / Keep it raw / Make this thumb rule". Never change the Telegram card format, keying or content (`telegram_notify.py`, `_tg_*`) to make it read better. Explain a confusing card in chat from the order log instead.

## updated_pfnet thumb rule (user 2026-12-17, B-2036)
"U will re calculate the pfnet using data used in backtest plus these real money trades to fill a field updated_pfnet. Wherever the
updated_pfnet is not null use this field for the viability rule. So if category is pfnet > 1.23 then, for that strategy, if updated pfnet is
available it should be > 1.23. But if updated pfnet is null then pfnet from backdated data should be used."
- updated_pfnet = (backtest net wins + real net wins) / (backtest net losses + real net losses), refreshed after every real exit, every category.
- Every viability threshold reads updated_pfnet when it is not null, else the backtest pfnet. Never stored as a viability flag; derived.

## Naked option buys exit the same day (B-2045, user 2026-12-18, thumb rule)
User 2026-12-18: "Exit must be done on same day as it is naked trade / And can't take it overnight / It's highly risky / Make this thumb rule".
- Every naked (unhedged) real option position, index (NIFTY/SENSEX) or stock, CE or PE, in every engine and view, is exited the same trading day.
- Index option legs: last entry NSE close - 20 min, sell close - 10 min (15:10 / 15:20 IST on a 15:30 close), close from the B-2020 calendar; never past 15:30.
- A strategy with a multi-day hold (4h/1d/swing) that drives a naked option leg is still flattened that day; overnight holds are never allowed for it.
- Still open at close - 5 min: RED alarm and forced exit through the owning engine. Applies to every category that can place a naked option.
- MCX too (user 2026-12-18 "Single leg all / Exit same day as of now"): every single-leg option, MCX included, exits the same day; MCX swing / multi-day cells no longer carry their real leg overnight (sold at the day's MCX exit minute, the paper twin may still run multi-day); the close - 5 net also covers mcx_fo at the day's MCX close - 5.
- User 2026-12-18 "Overnight not processed until I mention explicitly": no real option leg is carried overnight in any engine unless the user explicitly says so for it.

## Everything fires into this chat (B-2046, user 2026-12-18, thumb rule)
User 2026-12-18: "Every alaram or thread must be using this chat only / No separate chat or thread".
- Every scheduled task, send_later check-in and reminder binds to this session (persistent_session_id = this session); never create_new_session_on_fire or another session.
- 2026-12-18 audit: 6 enabled scheduled tasks already fire here; the poke-only "Deploy Gate Agent - manual invoke" (bound to another session) was disabled.
- "Thread" in bot code (e.g. the idx-ip engine thread) is a Python worker inside the bot, not a chat; the bot's own alarms go to Telegram as before.

## Validate every question for all trade categories (B-2211, user 2026-12-24, thumb rule)
User 2026-12-24: "When u raise any qs then it must be validated for all the category of trades. So make it a thumb rule."
- Before a question, issue, finding or proposal goes to the user, check it in the engine code and the data of every category: buy,
  short sell, swing, swing short, bidirectional, futures, single leg options (index, stock, commodity, View 6), multi leg options,
  commodity, currency. Paper-only categories count too.
- The message carries the result per category: affected, not affected (why), or not verified (what is missing).
- Trigger: the natural gas option question (B-2209) was raised for commodity options only; the same movement gap exists in the others.

## Never assume; fetch before replying (B-2047, user 2026-12-18, thumb rule)
User 2026-12-18: "Make it a thumb rule. Not to assume. But always pull or fetch info before replying. No need to hallucinate."
- Before stating any fact (live bot state, P&L, capital, counts, cause of an issue, what code does, account deposits), fetch it from
  the source: diag.sh endpoints, Kotak via the bot, the code (grep + read), git, Gmail, NSE MCP.
- Never present a guess as a finding. No "likely" / "probably" causes without a check. If a fact cannot be fetched in this turn,
  label it "not verified" and say what would verify it.
- Trigger: 2026-12-18 View 4 capital check, where the +Rs 14,777 gain was attributed to a "likely" missing deposit without checking.
- **Thumb rule (2026-12-22, B-2084, explicit user instruction: "those data you are not able to fetch for historical 5 year / Start storing them / And referring them for future reference after the storage / Make this thumb rule / So thay u do not need to buy data or you do not need to curtail tests or any activity due to shortage of data"):** every market-data history the bot or its research needs (target 5 years: daily bars, index and VIX, F&O end-of-day prices/OI, intraday bars as deep as the source allows, then accumulated daily) is stored once in the shared store and read from there first (`market_history.py`, GitHub Release `market-data-v1`; bulk data never goes into the git branches Render clones). A failed or empty fetch never overwrites or shrinks stored data. A test is not shortened because data is missing: record the gap, add it to the collector, and re-run when it has filled. Sources that do not offer 5 years of a series (Yahoo intraday) are stated as such; that depth builds up from the day collection starts. This does not relax "Prefer data from Kotak" for live decisions.
- **2026-12-22 user (deploy timing + paper wiring):** "deploy today after 09:35 IST or tomorrow at 08:30; / Mostly 8:30am / Until I mention" = every deploy waits for the 08:30 IST run unless the user names another time in that message. "which families, if any, to wire as paper variants; / Can code as paper variant to anything u want / Real real money transaction need pfnet >1" = standing yes to wire any researched family as a PAPER variant; a real-money entry needs that strategy's PFnet > 1 (a floor on top of the existing viability, risk and money gates, which all stay).
- **News entries are PAPER ONLY (user 2026-12-29, B-2254: "new entry should be moved to paper only for now. exit criteria should be decided by unfavourable news to already holding position").** Buys and shorts, `NEWS_REAL_ENTRIES = False`; this ends the B-1543 / B-1552 exception to the viability gate until the user says otherwise. Bad news (confirmed + confident, live tick) still closes any real share holding through its own engine and still blocks a new entry against it. Stops and strategy exits stay as they are.
- **Thumb rule (2026-12-22 ~21:10 IST, B-2168, user verbatim: "If u have any backtested data saying pfnet >1 / Then wire it for real money trade / Always follow this as thumb rule"):** a strategy with backtested PFnet > 1 is wired for real money. How Claude applies it (Claude's reading, told to the user): PFnet is measured at the cost of what is really traded (0.8% for shares, not the 0.10% futures cost) and on the trades the account can really size (1% risk of usable, Rs4,720 minimum delivery trade, CAPITAL_TRANCHES 2); every existing limit stays (daily loss cap, a stop on every trade, 50-trade minimum, kill switches, viability gate); each real-money change is still shown before it ships.
- **User 2026-12-30, on B-2267 (freefall days):** "for these free fall, if pfnet greater than 1 then wire it for real money too" and "wire irrespective of the category
  of trade, like swing or option ...if it is backtested then nothing more needed". So B-2168 holds for shares, swing, options and futures alike. The user's View 1 limits,
  1% risk, tranche, daily loss, margin and stop rules still refuse an order, with a logged reason. The index futures of `market_day.py` (View 8 tags, real leg through
  `fo_directional.py`, src `mday`) are therefore real; a same-day index short refused as a future is offered as a bought put. All other futures stay paper.

**Trading list = 250 names (user 2026-12-22, B-2098):** the Nifty 200 plus the next 50 Nifty 500 names by 6-month average market cap (`docs/nifty_next_ranked.json`, `TRADING_UNIVERSE_SIZE`). This replaces the 2026-09-14 "trade only in NIFTY 200" instruction. Cells validated on ranks inside the Nifty 200 keep that population.

- **GTT suggestions (user 2026-12-22 12:43 IST: "I do not want backup if there is already a SL for any holding"):** never suggest or place a
  backup GTT stop for a holding that already has a stop on Kotak (two stops on the same shares can both sell). GTT is suggested only for buying a
  missed swing stock at a set price; no index/option GTT. The bot itself has no GTT orders (Kotak app only).

## Backtest universe: the symbols in real-money trading (user 2026-12-28, B-2233)
User: "98 rules had been earlier tested on 200 symbols then it's good enough / No need to re test / Follow the same for less than 6month older
tested strategies / If new tests are to be done or test after 6m of older strategies / Then u can expand it to latest set of symbols
currently in real money trading / As currently its 250". Also 2026-12-28: "200 stock testing is good enough for real money".
- A result on about 200 stocks, less than 6 months old, decides wiring and real entry under the existing gates. No re-test on more stocks.
- A new test, or the re-test due at 6 months (`scripts/retest_due.py`), uses the list the bot trades at that time: `main.NSE_FULL_UNIVERSE`
  without the ETFs (250 stocks on 2026-12-28). State the list size and date with every result.
- A full-NSE result already in the registry stays as information. It does not take real money away from a rule that passed on about 200 stocks.
- PFnet > 1, the View 1 gate, sizing, stops and loss limits are unchanged.
- Replaces the 2026-12-23 rule (B-2195, "keep broader for all type of backtesting", full NSE decides) and the 2026-09-29 full-universe rule.

## Software upgrade checks (user 2026-12-28, B-2228)
User: "Make sure that on next sdk upgrade / Or any software upgrade or change / U must do all necessary checks". Applies to the Kotak SDK,
every Python package, Python itself, Render, Upstash, GitHub Actions and the data providers. Why: the 3.0.1 to 3.0.13 upgrade (26-Dec-2026)
was checked on orders, stops and ticks, not on the contract search. NSE option expiries came back 10 years early, so the bot could not buy a
real NSE stock or index option on 28-Dec (B-2224).
No upgrade is queued for a deploy until every step is done and its result is written in `docs/KOTAK_UPDATES.md` (other software: its backlog row):
1. Read the full release notes and compare the package code of the old and new version file by file, not only the notes.
2. List every call and every answer field the bot uses. Compare old and new answers for each one: names, types, units, dates, time zones,
   empty and error answers. For Kotak: login, limits, holdings, positions, order book, trade book, place / modify / cancel, contract search,
   quotes, live feed.
3. Install the exact new version where the tests run, print the version, then run the full suite. A suite run on the old version does not count.
4. Check each category with real answers: buy, short, swing, swing short, bidirectional, futures, single-leg options (index, stock, commodity,
   View 6), multi-leg, commodity, currency. For contracts on nse_fo, bse_fo and mcx_fo: expiry in the future, strike, lot size, call/put.
5. Write the way back (old version and its commit) before the deploy, and whether the old version still works.
6. After the deploy, and again after the first market open, repeat step 4 on the live bot. Read-only calls first, then the first real order of
   each kind. A category not seen working is reported to the user as "not verified", never as fine.
7. One upgrade per deploy, never mixed with a strategy change.

## Options views detail (moved word for word from CLAUDE.md, 2026-12-29 weekly context review)
- Single-leg options (user 2026-11-27, B-1757): candidates come from each index's ATM +-10 strike legs (CE+PE), chosen by
  our own logic, plus (user 2026-12-01, B-1786) each index's top-5 most-traded contracts, for every View 6
  variant. No exit by most-active rank. Real single-leg entries are gated by View 6's own option viability
  rule (B-1794, user 2026-12-01), not View 1. Sizing (B-1797): the same daily risk cap as View 4
  (realised loss + open reserved risk) and at most 50% of free Kotak cash across all single-leg options.
  Wired live (B-1799): real leg mirrors the paper entry (last entry 14:45), Kotak SL trails at the variant's
  trail, sold when the paper twin closes, swept 15:10 IST.
  Display name (B-1800, user 2026-12-01): `<roll>_SINGLE_<tag>`, roll = age (oldest = 1) from append-only
  `docs/view6_rolls.json`; run `scripts/view6_rolls.py` after adding a variant. Tags stay immutable.
- Sold strangles with the 3x adjustment (B-2252, user 2026-12-29 "wire it for real money execution after risk factoring", "deploy for real money",
  "keep it wired for real money"): the one real path of View 7, `fo_strangle_real.py`, following the paper strangles one lot at a time. Limits: F&O
  switch and ALL TRADING on, View 1 viability on the backtest numbers, planned loss (2x the premium + costs) within 1% of half the free cash and
  within today's loss room, Kotak's margin for both legs added plus that loss within half the free cash, a stop at Kotak per leg, never one leg
  alone. They are held to expiry, so they are kept overnight, the first sold options to be (no stop at Kotak 15:30 to 09:15 IST).
- **B-2256 / B-2257 / B-2258 (user 2026-12-29, verbatim: "whenever the pfnet is greater than 1, irrespective of capital reqwuired, then build it, wire it for real money, dry run these and complete the detailing part of it end to end."):** a rule the user brings that tests above PFnet 1 is built with its real side even when the account cannot carry it yet; "irrespective of capital" is about building, not about risk: the 1% risk, tranche, daily loss, margin, viability and stop rules still refuse an order that does not fit, with a logged reason. Wired so: the top 3 of the morning's buying and selling (`top3_break.py`, same-day buy and short engines, 1% fixed stop, out 15:10 / 14:50 IST); ratio spreads buy 1 / sell 1 / sell 3 (`fno_ratio_paper.py`, `fo_ratio_real.py`); weekly option sales (`fno_optsale_paper.py`, `fo_optsale_real.py`). The last two are kept overnight like the B-2252 strangles, all other sold options still leave the same day.
- **B-2367 / B-2368 / B-2369 (user 2027-01-02, verbatim: "if pfnet greater than 1 then it must be wired for respective category too. with diligent dry run steps"):** the books' rules: 27 option structures (`fno_book_paper.py`, real side `fo_book_real.py`, kept overnight), six candle rules on stock futures (`fo_bookfut_real.py`; `FO_FUTURE_REAL` stays off for every other share signal) and three buys of shares held 20 sessions (`book_shares.py`, swing engine). Every limit of the other real cells applies. The set's own loss is the stop, judged on every pass; each leg also rests a stop at Kotak.
- **B-2374 to B-2377 (user 2027-01-02, verbatim: "check till book 68 and finish all of them diligently"; "keep going for all page wise in all 68 books"):** books 26 to 68 under the same rule: 15 daily rules on stock futures
  (`book_rules.py`, paper in View 8, real through `fo_bookfut_real.py`), 8 share buys (`book_shares.py`) and 12 index rules on NIFTY and BANKNIFTY (`book_index.py`, traded 09:20 to 10:15 by `market_day.py`; stop in ATR of the
  day before). A bought put stands in for a refused same-day index short only where the put itself made 1.23 or more (View 1's limit) on exchange prices on 30 trades or more. A rule is built only when it also beats other shares on the same days and stays above 1
  without its 5 best days: averages over trades hide rules that live on a few crash days (B-2378). Results: `docs/BOOK_26_68_THUMB_RULES.md`.
- **B-2259 (user 2026-12-30, verbatim: "Build it backtest it and then decide basis the pfnet"):** View 7's sold strangle on stock options (`fno_stkstrangle_paper.py`), real through `fo_strangle_real.py` with every limit of the index strangles. Kept overnight, always out four sessions before expiry (physical delivery), closed on confirmed news either way. PFnet of the shipped code 1.59.
- View 7 multi-leg options (B-1801, user 2026-12-01): PAPER ONLY, `fno_multileg.py` + `_fno_ml_*`, /trade-view7, own
  viability rule (definition only), names `<roll>_MULTI_<tag>` (`docs/view7_rolls.json`, `scripts/view7_rolls.py`).
- Views 8/9 (B-1930, user 2026-12-08): PAPER ONLY, `fno_futhedge.py` + `_fno_fut_*`. A View 1-viable buy/short/swing/
  swing-short paper entry on an F&O stock opens 1 lot of its future (View 8) and future + bought put/call hedge (View 9);
  closes when that paper trade closes. /trade-view8, /trade-view9, /fno-fut-paper.
- Telegram (B-1933, user 2026-12-08): `telegram_notify.py` + `_tg_*` send a card per viability-passed real attempt (re-sent on any
  change) and :20 / 16:00 status; the watchdog and 4 PM review also dispatch `telegram-notify.yml`. Never put account ids in a message.

## 2026-12-31 (B-2290, B-2291, B-2281)
- **Thumb rule, combined backtest (B-2290).** User: "Build it and if pfnet >1 then make this active for live trading too. Across the instruments and category wherever
  applicable. And always use combined backtest data result for this decision. Not like. New data and old data". The PFnet that decides wiring and real money is the one over
  ALL days of the backtest together, at the cost of what is traded. A split into older and newer days is never the reason to refuse or allow; it may be mentioned as information.
  Every existing safety limit (View 1's slots, 30 trades, 1% risk, daily loss cap, stop on every trade) stays.
- **View 6's rule (B-2291).** User: "For view 6 the filter conditions has to be revamped with below factors just like view 1: Slot name, Min pfnet, Min trades, Max hold hrs".
  A slot asks exactly these; PFnet, trades and average hold are read from all closed paper trades of the variant (frozen quotes out). A slot without min PFnet and min trades
  admits nothing, so a definition saved before this change can never open real money. View 7 keeps its own form.
- **15-minute indicator (B-2281).** `indicator15.py`: Sell on shares (short engine) and on NIFTY / BANKNIFTY (View 8, a future or a bought put) is real inside every limit;
  Buy on shares (0.84) and Sell on commodity futures (1.98, its option not tested yet) are paper only in `indicator15_paper`; read them at `/indicator15`.

## 2027-01-01 (B-2341, B-2347, B-2348)
- **Views 7, 8 and 9 viability (B-2347).** User: "Make view 7 viablilitu rule same as view 6. And update" / "Do the same for view 8 and 9 too". Slots of min PFnet, min trades and
  max hold hrs, each view its own (fno_ml_viability, saved_by = the view), View 6's slots until the view saves its own. Shown only: the real orders of View 7 and View 8 still
  pass View 1's rule, until the user says these slots decide them.
- **View 5 table 5b (B-2341).** User: "5b table on view 5 does not have date wise profit %. Where are those data as done in view 6. Add them and keep populations each day".
- **View 11 (B-2348).** User: "I want SL and target both. And max hold time to be mentioned below each buy or sell signal".
