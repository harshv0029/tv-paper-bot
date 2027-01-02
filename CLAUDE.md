# CLAUDE.md (compact rule index)

Live, real-money NSE/MCX bot (Kotak Neo, hosted on Render). Mistakes cost real money.
This file is the short index, loaded every session. The full text, with the dated user
instructions, incidents and rationale, is `docs/CLAUDE_RULES_FULL.md`. Before you change
an area, grep that file for it (`grep -n -A12 "<keyword>" docs/CLAUDE_RULES_FULL.md`).
Every rule there still applies; this index never relaxes one. Where the two disagree, the
full file wins.

## Token discipline (2026-11-14 user: "do something so that token usage gets lower")
- Never read `docs/ACTIONABLES_BACKLOG.md` (~1.5 MB), `docs/STRATEGY_LEARNINGS.md`
  (~0.4 MB), `main.py` or `docs/CLAUDE_RULES_FULL.md` whole. Grep by ID or keyword, then
  read only that line range.
- To pick work, read `docs/BACKLOG_PROGRESS.md` (generated, short), not the backlog itself.
- Live checks: `scripts/diag.sh /health <log> [kotak] key a.b` (dispatch, wait, print named keys only).
  Full suite: `scripts/suite.sh <log>` (ast.parse + suite, prints failures + 1 summary line).
  Results docs: `scripts/regen_results_docs.sh` (regenerates both inside pytest; no temp test file).
- Test output: run pytest with `-q` to a log file and show only the `tail -3`. Focused
  tests while working; the full suite (~20 min) runs once, in the background, before a commit.
- Edit the backlog and learnings with append, sed or Edit on the exact rows. Never rewrite
  them whole.
- Subagents: at most 3 at once (user 2026-11-15; was 2). Each gets a tight brief with file:line pointers and must
  return a patch path plus a report of 15 lines or less. Parallel agents each re-read the
  repo and hit the 5-hour usage limit (2026-11-14: two agents died on it).
- Replies follow the footer below. No step narration, no repeated context, no long pasted output.
- Near 150k context, save state to git and the backlog, then remind the user to /compact.
- Weekly context review (user 2026-11-15, B-1595): every Tuesday 05:00 IST (scheduled task).
  Lower context automatically where you can (trim always-loaded text, helper scripts, shorter
  outputs). List suggestions that need the user under "Input required" in every reply until
  the user responds to them.

## Branch, commit, deploy
- **Code permission thumb rule (user 2026-12-10, "Every time. Make it a thumb rule"):** never change code without asking the user first
  (say what, where, why; wait for a yes). When the change is finished and tested, ask again before committing or pushing it.
  Two asks per change, every time, every category. A standing "go" in an earlier message never covers a later change.
  Docs/backlog rows the user asked for are not code. Scheduled-task and outage auto-heal grants stay as written.
- Work only on `claude/confident-fermi-mlqbka`. No PRs. Before any reset or force-push,
  run `git log --oneline <branch> ^origin/main` and keep unmerged work (2026-09-14 incident).
- A transfer pack or summary is a claim. Verify against git before relying on it.
- Every commit needs: the full suite green, `ast.parse(main.py)`, and the attribution footer.
  Never edit code while the suite is running.
- Deploy only on the user's explicit "deploy X" (sole exception: render-watch outage auto-deploy, user grant 2026-11-18, see the skill). Use `deploy-gate.yml` with ref `main` and
  source_ref set to the working branch. Real-exit fixes are shown to the user before deploy.
- A commit to main restarts Render (~8-11 min). Batch merges.
- ONE production deploy per day, at 08:30 IST, outside market hours (user 2026-12-02 "Make it a discipline").
- Everything queued for a trading day is committed and pushed by 08:29 IST and ships in that day's 08:30 IST deploy (user 2026-12-23).
- At most 2 production deploys per IST day, 08:30 included (user 2026-12-18, B-2056); a 3rd "deploy X" queues for the next 08:30.
  Exempt: outage auto-deploy and a protection fix the user says to ship now.
  The user's "deploy X" queues X in `docs/DEPLOY_QUEUE.md`; the 08:30 IST scheduled task deploys the queue once.
  Outside market hours: no other deploy that day (outage auto-deploy: see the full rules file).
  During market hours (09:15-15:30 IST) the user's "deploy X" deploys RIGHT AWAY, every time (user 2026-12-03, B-1851),
  never inside 09:05-09:35 IST (runs at 09:35 then).
- GitHub Actions: one run in flight and one queued. Order by urgency: gate and safety first,
  small runs next, big matrices last.
- Whenever you wait on a platform, arm a `send_later` check-in at the expected finish time.
  Never sit idle: start the next backlog item meanwhile.
- **Software upgrades (user 2026-12-28, B-2228):** no SDK, package or platform change is queued until the 7-step check in the full file
  ("Software upgrade checks") is done for every category, on the new version, and repeated live after the deploy and the first open.
- All times shown to the user are IST, labelled. Convert UTC at the tool boundary.
- Subagents never push, dispatch, deploy, call Kotak or Render, or post to GitHub. The
  coordinator merges their work by patch, runs the suite, and pushes once.

## Real-money safety (never relax without an explicit user ask)
- **Thumb rule (user 2026-12-15, B-2018): risk management is the top-most priority.** It outranks bigger size, more entries and
  faster profit. Never raise per-trade risk (1% of usable), the tranche split (CAPITAL_TRANCHES 2) or the daily loss cap to get
  bigger trades; the user declined 10k-15k sizing for this reason. A change that raises risk is proposed only if the user asks.
- **Win-rate size (user 2026-12-30, B-2262, "No more halving"):** every new real order in every category = floor(win rate x risk-adjusted
  quantity), win rate = the strategy's closed real trades that made money after charges, all to date; under 5 closed trades = full quantity.
- No trade without an SL or SL-M, in any category.
- The 09:15 IST open: protect every open holding first. The exchange cancels all resting
  orders at 15:15 IST (15:30 from 07-Dec-2026, revised CAS, B-1862). That is not a bug, and you never re-place an SL after it.
- Every open position, tracked or not, long or short, every category, is checked against
  Kotak every 5 min. Run this in-process (`_scheduler_tick`). The Actions cron is only a
  secondary check. An unprotected position is auto-healed, and the alarm stays loud when
  healing fails.
- Kotak is ground truth. Each governance pass goes in this order: (1) Kotak
  positions/holdings, (2) order book, (3) compare with the DB, (4) act through the owning
  engine. The DB is rewritten from Kotak, never the reverse. Net out T+1 holdings lags.
  Never act on cached order or position fields.
- Engine ownership: a position is entered, managed and exited only by its own category's
  engine.
- Every real order or cancel is logged with `reason=`, mirrored to Upstash, and journaled
  in git.
- Upstash sleeps outside market hours (09:00-15:45 IST trading days), every month (user 2026-12-03, B-1865); ask before any off-hours use.
- View load time (user 2026-12-08, B-1918, thumb rule): every Render view (Views 1-7) loads in <= 10 s, measured by
  `view-speed.yml`. A change that makes a view slower is not done until it is back under 10 s.
- Usage limits (user 2026-12-07, B-1902): Render bandwidth <= 25 GB a month; Upstash within its monthly quota. Every change that adds
  Render egress or Upstash traffic states its expected monthly size against both budgets before it ships.
- No state lives only on Render's disk. A new table or state needs an Upstash mirror plus
  a restore-on-wipe test. A new real-position table also needs the 5-min governance backfill.
- Ask before adding any new kill switch. There are three: equity, F&O and swing. Share one
  of them.
- A rule that blocks or decides real entries is shown to the user before it ships. The
  sector cap is 50% of the whole account (B-2069, user 2026-12-21; was 25%).
- A fired trigger is never dropped silently. It is rejected only under the viability, money
  or other-rule flags, with a logged `skipped_*`. The 1-share round-up (B-1509) is OFF since 2026-11-27 (B-1761);
  real positions exit in one order, no tranches (B-1762),
  except a bonus/split holding Kotak lets sell only in part: sell that part, the rest once credited (B-1795, user 2026-12-01).
- Single-strike options always use a trailing SL.
- Every resolution is applied to every category it can touch: buy, short, swing,
  bidirectional, futures, options, options_multi, commodity, currency. Add a per-category
  coverage line.
- **Thumb rule (user 2026-12-24, B-2211): "When u raise any qs then it must be validated for all the category of trades."** Before raising
  any question, issue or proposal, check it in the code and data of every category above, and show the result per category.

## Strategy research and wiring
- The goal is net profit after the 0.8% cost model. "Better" means more profitable.
  Prefer faster capital turnover (return per day).
- Wiring: pooled PFnet > 1.00 (strict) is the only wiring condition. Wire every variant
  that can enter. The user's View 1 viability definition gates real entry. Order variants
  by return per day. Never store a viability flag; derive it from the raw metrics.
- **Test universe (user 2026-12-28, B-2233; replaces B-2195 "full NSE decides"):** a test on about 200 stocks that is less than 6 months old
  is good enough for wiring and real money. Do not re-test it on more stocks; a full-NSE number is information only.
- Every NEW backtest and every 6-month re-test runs on the symbols currently in real-money trading (250 today: `main.NSE_FULL_UNIVERSE`
  without the ETFs), not the full NSE list. Call the real `main.py` functions. Test both directions, every
  candle size (1m/5m/15m/1h/4h, plus 1d where it fits) and the ATR/param sweep. For fixed
  stops, also test the trailing-stop set.
- Stop/exit thumb rule (user 2026-12-08, B-1907, "Always"): every backtest also sweeps the stop width from
  tight to wide (ATR k 0.5/1.0/1.5/2.5/4.0), R-based exits (1R/1.5R/2R/3R targets, breakeven at 0.5R/1R)
  and the trailing SL (ATR from entry, armed at 1R, and 2% / 5% of the best close, B-1908), on every candle size. Template: B-1905 `EXIT_SPEC`.
- **Thumb rule (user 2026-12-22, B-2084): store market data once, then reuse it; never curtail a test for lack of data.** Any history
  fetched or missing goes into the shared store (GitHub Release `market-data-v1`, read with `market_history.load`), never bulk in git.
  Check the store first; a gap = add it to the collector, say what is missing, and re-run once it has filled. Do not buy data.
- Paper wiring (user 2026-12-22): any researched family may be wired as a PAPER variant without asking which; a real-money entry needs
  PFnet > 1 on top of every existing gate. Deploys wait for 08:30 IST unless the user names another time.
- **Thumb rule (user 2026-12-22, B-2168): backtested PFnet > 1 = wire it for real money.** Measured at the cost of what is really
  traded (0.8% shares) and on trades the account can size. Every existing safety limit stays; show each one before it ships.
  The PFnet that decides is the COMBINED one, all backtest days together; never split it into old and new data for this decision (user 2026-12-31, "always use combined backtest data result").
  In every category, with no further proof asked for (user 2026-12-30: "wire irrespective of the category of trade ... if it is backtested then nothing more needed").
- Never tune blind off one result. Use structured sweeps instead.
- Name every variant with the grammar `<family>__<variant>__<dir>__<tf>__<params>__v<N>`.
  Tags are immutable and never merged with another name. Register every result, pass or
  fail. Regenerate `docs/STRATEGY_RESULTS_LOG.md` in the same commit.
- Methodology is in `docs/INDICATOR_COMBINATORICS_METHODOLOGY.md`. When the user shares a
  book or resource, try every strategy in it.
- Re-test every registry tag every 6 months (`scripts/retest_due.py`).
- Market rule news (B-1864, user 2026-12-03): the daily review reads `/market-rule-news`; every `new` item is checked against the bot, fixed before its effective date, and recorded in `docs/market_rule_news_seen.json`.
- NSE official MCP (`mcp__NSE_Bhavcopy__*`, `mcp__NSE_LIVE__*`, B-1669): user 2026-11-22 "use them whenever you think useful". Research, reviews and data checks only; never a real entry/SL source (1-3 min delayed, informational terms).
- Single-leg options (View 6, B-1757): real entries are gated by View 6's own viability, not View 1; its slots ask min PFnet, min trades and max hold hours, as View 1 (user 2026-12-31, B-2291); the View 4 daily risk cap applies, at most 50% of
  free cash; last entry 14:45, swept 15:10 IST. The holiday put (B-2317) meets those numbers with its backtest, not its paper record. After adding a variant run `scripts/view6_rolls.py`. Detail: full file, "Options views detail".
- Views 7, 8 and 9 (multi-leg options, futures, hedged futures) are PAPER ONLY, except these View 7 cells, real inside every limit and the only
  sold options kept overnight (user 2026-12-29): sold strangles (B-2252, `fo_strangle_real.py`), ratio spreads (B-2257, `fo_ratio_real.py`),
  weekly option sales (B-2258, `fo_optsale_real.py`), book structures (B-2367, `fo_book_real.py`), stock strangles (B-2259, `fo_strangle_real.py`; out 4 sessions before expiry). Names, files and pages: full file, "Options views detail".
- View 8's index futures of `market_day.py` (B-2267/8/9, user 2026-12-30: freefall, NIFTY higher-high and NIFTY + India VIX days) are real inside
  every limit; a bought put stands in for a refused same-day short. The books' 46 stock-future rules (B-2369, B-2375, B-2386, `fo_bookfut_real.py`) and 12 index rules (B-2374, B-2377, `book_index.py`) too. All other futures stay paper.
- **Thumb rule (user 2026-12-18, B-2047): never assume, always fetch before replying.** Every factual claim is read from its
  source (Kotak/Render endpoints, code, git, Gmail, NSE MCP) first; no guessed causes. Unfetchable = say "not verified" + what is needed.
  Confirmed again 2026-12-31 ("Always validate rather than assuming and reply to me directly"): validate first, then give the direct answer in the first line.
- **Thumb rule (user 2026-12-18, B-2046): every scheduled task, alarm check-in and reminder fires into THIS chat only**
  (persistent session; never create_new_session_on_fire, never another session or a separate thread). The bot's own alarms still go to Telegram.
- **Thumb rule (user 2026-12-18, B-2045): naked option buys exit the SAME DAY, never overnight.** Every unhedged real option
  leg (index, stock or MCX, CE/PE, any engine/view) is sold before its exchange close (index 15:20 IST; MCX the day's MCX exit
  minute), multi-day drivers included; a leg still open at close - 5 min = RED alarm + forced exit. Detail: full rules file.
- **Thumb rule (user 2026-12-16, B-2025): Telegram cards stay RAW.** Never change their format, keying or content to make them read better; explain a confusing card in chat instead.
- Never put account ids in a Telegram message. The watchdog and 4 PM review also dispatch `telegram-notify.yml` (B-1933, detail in the full file).
- `docs/STRATEGY_LEARNINGS.md`: add an entry for every strategy, result or exit discussion.
  End each entry with a "Profit-booking / exit takeaway" line.

## Backlog and process
- `docs/ACTIONABLES_BACKLOG.md` is the single backlog. Every actionable, new strategy or
  new indicator gets its own row; every new finding too, in the same turn it is found (user 2026-12-31, "Always"). Close rows with evidence. Never delete a row, and never
  skip an item: park it with a reason instead.
- **Thumb rule (user 2026-12-31, "Do not allow my miss. Strictly"): a scheduled or ordered job is never skipped.** No reason counts (long chat, late start, similar work done that day).
  Every NSE trading day has its row in `docs/strategy_research_log.json` (B-2303); the 16:00 review writes it, the 07:06 check and the 16:00 review look for a day without one or still owed and run it first.
- Decide open questions yourself, as the owner would. Ask only when the choice is
  irreversible, spends money outside the rules, or needs something only the user has.
- Keep working until the backlog is closed. Run each NSE no-entry day check and the daily
  review.
- Categories come from `strategy_registry.TradeCategory` and `CATEGORY_LABELS`. A new
  category ships with its session in `_CATEGORY_SESSIONS`.

## Reply footer (every reply, in this order)
1. Next actionable
2. Completed
3. Decisions
4. Input required
5. Backlog % (closed / total, from `python3 scripts/backlog_progress.py`)
6. Context (approx Xk / 200k)
