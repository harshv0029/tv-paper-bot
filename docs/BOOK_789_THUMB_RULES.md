# Books 7, 8, 9: rules of thumb (B-1887)

User 2026-12-07 IST: "read each one to add thumb rules for better profitability and better learning and better decision making".
Sources: docs/7 Alpha Masters, docs/8 When Genius Failed (Bookey summary), docs/9 Advances in Financial Machine Learning (companion). Line numbers refer to `pdftotext -layout` output.

Status key: rules marked USER-APPROVAL change real entries, sizing or exits and ship only after the user says so (and after a full-universe backtest where they gate trades). Report-only rules (journals, post-mortems, trial counts, DSR/PBO reporting, purge/embargo) are being built under B-1890.

## Alpha Masters (Maneet Ahuja, 2012): rules for the NSE bot

Source: `books/b7.txt` (7,155 lines, read in full: foreword, preface, chapters 1-9, afterword).
Line numbers point at the txt file. **USER-APPROVAL** = the rule would change real-money entries,
sizing or exits and must be shown to the user before it ships (CLAUDE.md real-money rules).
Every gating rule must first pass the normal full-universe backtest (pooled PFnet > 1.00, 0.8% cost)
as a registered variant/overlay before anyone proposes it for live use.

| # | Rule (one line) | Manager / chapter, line | Category | How the bot applies it (checkable) | Flag |
|---|---|---|---|---|---|
| 1 | Write down why you took each trade, then compare it with what happened after the close. | Dalio, ch1, L1149-1152 | process-review | At entry, store a thesis record per trade (variant tag, trigger values, planned SL, planned target/trail, expected hold time, expected R). At the daily review, list each closed trade with planned vs actual exit reason, R and hold time, and tag mismatches (e.g. `exit_earlier_than_planned`). | - |
| 2 | Pain plus reflection equals progress: post-mortem every bad loss. | Dalio, ch1, L599-601; Tepper, ch5, L3508-3510 | process-review | Every real trade that loses more than 1R, or exits by gap-through-SL, gets a root-cause tag in the daily review (signal / sizing / slippage / gap / data / engine bug). Any tag that occurs 3+ times in 20 trading days opens a backlog row automatically. | - |
| 3 | The most common mistake is believing what worked in the past will keep working, and levering up on an over-optimised backtest. | Dalio, ch1, L966-972 | process-review | Report every variant's in-sample vs out-of-sample (last 20% of history, walk-forward) PFnet next to the pooled PFnet. Flag variants whose OOS PFnet < 1.00 or less than half their IS edge. Report only; using it to block wiring is a change to the wiring rule. | USER-APPROVAL (if used as a wiring gate) |
| 4 | Balance and diversification matter more than any single bet: 15+ good uncorrelated bets cut risk about 80%; judge correlation by driver, not just by the number. | Dalio, ch1, L1043-1069 | sizing-risk | Group open positions by driver (same sector index, same F&O underlying, same variant family + direction). Count each group as one bet: cap open risk per group (e.g. 2x single-trade risk) and report "effective independent bets" (rolling 60-day return correlation > 0.7 merged) on /health and in the daily review. | USER-APPROVAL |
| 5 | In a shock, positions that looked diversified all become correlated; keep a pre-defined crisis indicator that triggers action mechanically. | Dalio, ch1, L861-871, L920-927, L947-950 | regime | Define a stress flag from data the bot has: India VIX up > 25% day-on-day, or NIFTY 50 down > 2.5% intraday, or advance/decline < 0.2. While it is on: no new entries in the trend-continuation long variants and new-entry risk halved elsewhere. SLs are never loosened. | USER-APPROVAL |
| 6 | Many positions will be wrong at any time; one market losing for years is not surprising; understand your strategy's risk and do not overreact or change what you do mid-drawdown. | Wong, ch2, L1397-1400, L1408-1419 | process-review | For each wired variant, bootstrap its backtest trades to get the 95th-percentile max losing streak and max drawdown. A variant in a live losing streak is only flagged for review when it breaches that band. No ad-hoc parameter edits inside the band (log `within_expected_dd`). | - |
| 7 | Protect your chips: you do not need to lose 100% to be out of the game; 40-50% is enough. | Wong, ch2, L1427-1437 | sizing-risk | Track account equity peak-to-trough. At -10%, halve per-trade risk for new entries. At -20%, stop new real entries through the existing equity/F&O/swing kill switches (no new switch). Exits and SLs keep running. | USER-APPROVAL |
| 8 | Review every two weeks where you made and lost money: people often spend 80% of their risk where they get 20% of the return. | Lagrange, ch2, L1543-1548 | process-review | Run a fortnightly attribution over all categories: share of initial risk taken (sum of entry R in rupees) vs share of net PnL, per variant and per category. Flag any variant whose risk share is more than 2x its PnL share over 30+ trades as a downsizing candidate. | USER-APPROVAL (for any resize) |
| 9 | It is no crime to be wrong, but recognise it early and reverse decisively. | Lagrange, ch2, L1585-1593 | exit | Backtest a "thesis-invalidation" exit per family, e.g. a breakout long that closes back inside the breakout range within N bars exits at market before its SL. Register it as its own variant tag and wire it only if it lifts PFnet or return per day. | USER-APPROVAL |
| 10 | Seek asymmetry: lose little if wrong, make many times that if right. | Paulson, ch3, L2053-2056, L2106-2108; Weinstein, ch9, L5856-5857, L6058-6061; Ackman, ch6, L4737-4739 | entry | Compute net reward:risk at entry: (target or median backtest MFE minus 0.8% cost) / (SL distance plus 0.8% cost). Skip triggers below 1.5 with a logged `skipped_low_rr`. Trailing-only variants use the backtest median winner/loser ratio instead. | USER-APPROVAL |
| 11 | Cap single-name concentration (Paulson kept a winner below 8% of the book). | Paulson, ch3, L2350-2354 | sizing-risk | At entry, cap any single symbol's notional at X% of account value (proposal: 8%) across all categories combined. Entry-time cap only: real positions exit in one order (B-1762), so the bot never trims a winner in tranches. | USER-APPROVAL |
| 12 | Do not buy a collapsing name until a floor is visible ("investing in banks at the wrong time is very risky"; the government white paper "established a floor"). | Paulson, ch3, L2318-2322; Tepper, ch5, L3620-3623 | entry | For oversold/mean-reversion long variants, require a floor signal before entry: the stock is not printing a new 52-week low that session, and either the prior day's low held or the price reclaimed the 5-day high. Backtest it as a filter on the existing tags first. | USER-APPROVAL |
| 13 | Nothing is right in all markets at all times: know which regime you are in and which one variable matters now. | Paulson, ch3, L1611, L2463-2468, L2569-2572; Tepper, ch5, L3446-3449, L3679-3681; Loeb, ch7, L5065-5067 | regime | At entry, tag each trade with the regime: NIFTY above/below its 200-day SMA, India VIX band (<13 / 13-20 / >20), and expiry week yes/no. The daily review reports PFnet per variant per regime. Gate a variant off in any regime where it has PFnet <= 1.00 on 30+ trades (derived, not stored). | USER-APPROVAL |
| 14 | First ask how you could get hurt; look at the upside only once the downside is known. | Lasry, ch4, L2690-2693, L2925-2927 | sizing-risk | For any position held overnight (swing, futures, options), size on max(SL distance, the symbol's 95th-percentile overnight gap over 1 year), so a gap through the SL-M still fits inside the daily risk cap. Log both numbers on the order (`reason=`). | USER-APPROVAL |
| 15 | Keep 10-20% cash and use no leverage: leverage forces you to act irrationally when markets are irrational; levering a mediocre trade only adds risk. | Lasry, ch4, L2928-2933; Loeb, ch7, L4962-4971 | sizing-risk | Keep at least 15% of free Kotak cash unallocated for new triggers. Never use MTF/margin funding for cash equity. Size F&O on notional SL loss (lots x lot size x SL distance) against the risk cap, never on "margin available". | USER-APPROVAL |
| 16 | Markets can turn illiquid much faster than you expect. | Tepper, ch5, L3473-3476 | entry | Order quantity <= 1% of the 20-day median daily volume (cash) or <= 2% of the strike's open interest (options). Larger triggers are cut down, or skipped with `skipped_illiquid`. Also log realised SL-M slippage vs expected in the daily review. | USER-APPROVAL |
| 17 | Do not let outside pressure or emotion override the plan (Tepper covered his Nasdaq short five weeks before the crash because investors pushed him). | Tepper, ch5, L3346-3352; Ackman, ch6, L4744-4745 | psychology | Every manual or off-system close or entry is logged with `reason=manual_override`. The daily review shows the override PnL against what the system exit would have made (computed from the paper twin). Report weekly so overrides are judged on evidence. | - |
| 18 | Judge process over outcome: a bad process with good results is the most dangerous (Russian roulette); be careful of the opinion you are overconfident in. | Loeb, ch7, L5256-5263; Dalio, ch1, L1252 | process-review | No variant is ranked up, scaled up or praised in the review on fewer than 30 trades. Show a 95% CI for PFnet next to every win streak. A variant with high PnL but out-of-spec fills, late SLs or skipped protection steps is flagged as a process failure even when it made money. | - |
| 19 | Run net exposure inside a band and balance longs against shorts. | Loeb, ch7, L4955-4961; Weinstein, ch9, L6119-6122 | regime | Compute net directional exposure across all categories every 5 minutes (long notional minus short notional, with option delta-adjusted notional) as % of account. Keep new entries within a band (proposal: -50%..+70%). Outside the band, only entries that reduce net exposure are allowed, logged `skipped_net_exposure`. | USER-APPROVAL |
| 20 | Count the "return on invested brain damage": time sunk in a low-return situation has an opportunity cost (Tepper missed subprime while stuck in Delphi). | Ackman, ch6, L4025-4030, L4556-4558; Tepper, ch5, L3570-3579 | process-review | Rank research and backlog items by expected PnL or risk reduction per engineering hour. Park any research thread that produced no wireable variant after 3 sweep rounds, with a logged reason, so time moves to higher-return work. | - |

## Per-category coverage
Rules 1-3, 6, 8, 13, 17, 18 and 20 apply to every category (buy, short, swing, bidirectional,
futures, options, options_multi, commodity, currency).
- Rules 4, 7, 11, 15 and 19: all real categories. Rule 15's F&O notional sizing covers futures,
  options, commodity and currency.
- Rule 5: all categories (new-entry throttle only).
- Rule 9: per-variant exit overlay, all categories.
- Rule 10: all categories. Single-leg options use View 6's own viability rule as their base gate.
- Rule 12: buy/swing/bidirectional long mean-reversion only.
- Rules 14 and 16: swing, futures, options, commodity, currency (rule 16 also cash intraday).
- View 7 (options_multi) stays paper-only. There, the rules are reporting-only.

## Not applicable (needs data the bot does not have)
- 13D/activist stakes, board fights and spin-off catalysts (Ackman, Loeb).
- Forensic accounting and fundamentals: footnotes, gain-on-sale, goodwill, insider-sale screens (Chanos).
- Merger-arb deal spreads, deal-break legal risk and competing-bid odds (Paulson).
- Capital-structure and recovery analysis of distressed debt, trade claims and bankruptcy plans (Lasry, Tepper).
- CDS, recovery swaps and credit-vs-equity basis trades (Weinstein).
- Macro debt-cycle and currency-regime models (Dalio).
- Gold-denominated share class, fund AUM "sweet spot", investor gating and redemptions.

## Rules of thumb: b8 "When Genius Failed" + b9 "Advances in Financial Machine Learning"

Source files (both read in full):
- b8 = `/tmp/claude-0/-home-user-tv-paper-bot/ead64cac-ecd8-54bc-96cd-ddd3c566f8d3/scratchpad/books/b8.txt` (2156 lines, Bookey summary + quotes + Q&A of the LTCM story)
- b9 = `/tmp/claude-0/-home-user-tv-paper-bot/ead64cac-ecd8-54bc-96cd-ddd3c566f8d3/scratchpad/books/b9.txt` (9319 lines, AFML figures/equations/snippets companion; very little prose, so several AFML rules are drawn from equations and code, cited by line)

Legend:
- `L<n>` = line number(s) in the txt file.
- Category: entry / exit / sizing-risk / regime / backtest-validation / process-review / psychology.
- **USER-APPROVAL** = would change real-money entries, sizing or exits (or adds a gate beyond the CLAUDE.md
  wiring rule "pooled PFnet > 1.00 is the only wiring condition"). Ship these as report-only first; switch on
  only after the user's explicit yes.
- Everything not marked is report-only / research / process and can ship without changing real orders.

---

## Book 1: When Genius Failed (b8), 15 rules

| # | Rule (one line) | Line(s) | Category | How the bot applies it (concrete, checkable) |
|---|---|---|---|---|
| 1 | "Ride your losses until they turn into gains" is the founding mistake: never widen or remove a stop to wait for convergence. | L83-87, L1109-1117 | exit | Add a test that asserts every engine's SL can only move toward profit (trail) and never away; log `skipped_sl_widen` if any code path tries. (Already a hard rule; this is the regression test.) |
| 2 | Markets can stay irrational longer than you can stay solvent; a correct thesis with a wrong timeline still ruins you. | L1053-1054, L1723-1730 | exit | For mean-reversion families, require a time (vertical) barrier in the backtest and report PFnet with vs without it; list families whose losers are concentrated in the longest-held trades. |
| 3 | Leverage turns tiny edges into big returns and small adverse moves into ruin. | L1336-1343, L1395-1401, L1489-1500 | sizing-risk | Daily review prints gross exposure / equity and F&O notional / margin per category; alarm if gross exposure exceeds a configured cap. Changing the cap = **USER-APPROVAL**. |
| 4 | Trades you think are diversified become one trade in a crisis (correlations go to 1). | L1811-1815, L1913-1915, L2001-2007 | sizing-risk | Nightly "risk aggregator": cluster open positions by 60-day return correlation (>0.6) and report the summed SL-risk per cluster plus a "all SLs hit same day" loss figure. A cap on cluster risk = **USER-APPROVAL**. |
| 5 | Life always has a fat tail; volatility estimated from history understates extreme moves. | L1030, L386-388, L1451-1455 | backtest-validation | Every backtest reports worst single day, worst trade in R, and count of trades that gapped through SL; SL fills in backtest use the bar open when it gaps past the stop (not the stop price). |
| 6 | Liquidity is not guaranteed: when you must sell into no buyers, prices run beyond the bell curve. | L1006-1008, L1065-1066, L1079-1081, L1096-1097 | sizing-risk | Report each real position's qty as % of 20-day ADV and flag >1%; backtests drop/flag fills where qty > 1% of bar volume or the stock is at a circuit limit. A hard ADV cap on entries = **USER-APPROVAL**. |
| 7 | Edges decay when capital crowds in and spreads narrow; past profit is not future profit. | L488-490, L568-571, L1575-1582 | regime | Daily review keeps a rolling 60-trade live/paper PFnet per wired variant next to its backtest PFnet and flags variants whose rolling PFnet < 1.00 for two consecutive reviews. Auto-unwiring = **USER-APPROVAL**. |
| 8 | Do not drift into markets you have no expertise in just because your model "should work there". | L598-611, L1611-1617, L1679-1685 | process-review | A new family/category (e.g. View 7 multi-leg) stays paper-only until it has its own full-universe backtest with OOS PFnet > 1 and >= N paper trades; checked by a registry field, not by analogy to another family. |
| 9 | "Picking up nickels in front of a bulldozer": high win rate with rare huge losses is short-volatility insurance, not skill. | L653-656, L1457-1464, L1653-1661 | backtest-validation | Registry stores win rate, avg win, avg loss, max loss and return skew per variant; flag any variant with win rate > 70% and max loss > 5x avg win (critical for option-selling / View 7). |
| 10 | Opportunity is richest in turbulence, but only for those still solvent to exploit it. | L1003-1004, L1009-1012, L1303-1312 | regime | Backtests report PFnet split by India VIX tercile; prefer "size down in high VIX" over "switch off". Any VIX-based size scaling of real entries = **USER-APPROVAL**. |
| 11 | Risk (known odds) is not uncertainty (unknown model); relying on the past as the measure of future risk is the error. | L1028-1029, L1404-1411, L1443-1446 | process-review | Daily review compares each variant's live trade outcomes with its backtest R-distribution and flags any day where realised loss is outside the backtest's 1st-99th percentile band. |
| 12 | Success breeds overconfidence ("because we're smarter"); size and risk crept up after good years. | L1015-1016, L1035, L408-412, L1866-1877 | psychology | No automatic size increase after a winning streak; any change to per-trade risk or caps must cite a re-run backtest, never recent P&L. Check: git log for risk-cap changes always references a backtest result. |
| 13 | Failure to "connect the dots": data existed but nobody aggregated the total exposure. | L1032-1033, L1526-1534, L1995-1999 | process-review | One consolidated exposure view (by category, sector, correlation cluster, long/short) built from Kotak ground truth in each governance pass, in the daily review output. |
| 14 | Funding and goodwill vanish exactly when you need them (banks tightened credit; friends retreated). | L858-865, L1826-1833, L1949-1952 | sizing-risk | Track margin utilisation (used / available from Kotak) per pass; alarm above 70%. Reserving a fixed free-cash buffer on entries = **USER-APPROVAL**. |
| 15 | Post-mortems that admit no fundamental mistake repeat it; denial and over-optimism worsen a crisis. | L842-847, L1933-1939 | process-review | Every incident entry in the daily review must have a "root cause" and "what we got wrong" field; the review fails its own checklist if either is empty. Stress-test crisis windows (e.g. Mar-2020) per family as part of this (L1958-1965). |

---

## Book 2: Advances in Financial Machine Learning (b9), 15 rules

Note: the bot ranks by PFnet, not Sharpe. Where AFML uses SR, compute per-trade SR = mean(net trade return) /
std(net trade return) on the same trades, and annualise with trades/year. Report it next to PFnet; it does not
replace PFnet.

| # | Rule (one line) | Line(s) | Category | How the bot applies it (concrete, checkable) |
|---|---|---|---|---|
| 1 | The more variants you try, the higher the best one scores by luck alone: E[max SR] grows with the number of trials I. | L3350-3370 (Eq 41-42) | backtest-validation | Registry logs N_trials per family (every param/TF/direction combo tried, pass or fail). Each family report prints N_trials, var of trial SRs, and the expected max SR under zero skill next to the best variant's SR and PFnet. |
| 2 | Deflate the winner: require Probabilistic SR against the trial-adjusted threshold SR* (the deflated Sharpe ratio), accounting for skew, kurtosis and sample length. | L5427-5439 (Eq 52 PSR), L5455-5461 (Eq 53 SR*) | backtest-validation | Compute DSR = PSR(SR*) for every variant, with SR* from Eq 53 (V[SR_n] and N = N_trials of that family). Report it next to PFnet. Making DSR > 0.95 a wiring gate = **USER-APPROVAL** (changes which variants trade real money). |
| 3 | Measure the probability of backtest overfitting (PBO): the best in-sample config often ranks below median OOS (example PBO 0.74, OOS SR regresses negatively on IS SR). | L3188-3247 (Fig 11.1-11.2), L3166-3177 (Eq 37 CSCV combinations) | backtest-validation | Per family: split the history into S=16 blocks, run CSCV, report PBO and the slope of OOS PFnet on IS PFnet across variants. Flag any family with PBO > 0.5 or negative slope; its "best" variant is not trusted. |
| 4 | A selected rule is overfit if its OOS performance is below the median OOS performance of all rules tried. | L3416-3438 (Eq 44, Definition 2) | backtest-validation | For each wired variant, print its OOS PFnet rank within its family; flag "overfit" when it sits below the family's OOS median even though OOS PFnet > 1. |
| 5 | Purge and embargo: drop training samples whose label window overlaps the test window, plus an embargo gap after it. | L2192-2206 (purge), L2233-2246 (embargo), L2257-2285 (PurgedKFold), L390 | backtest-validation | In the 70/30 split, exclude IS trades whose exit bar falls in the OOS window and start OOS only after an embargo of max(holding period, longest indicator lookback) bars. Test: count of IS trades with exit_ts >= oos_start must be 0. |
| 6 | Walk-forward / a single split is one path with high variance; combinatorial purged CV gives a distribution of OOS paths. | L3258-3272 (WF drawback), L3295-3320 (Eq 39-40), L3381-3405 (Eq 43) | backtest-validation | Add CPCV with N=6 groups, k=2 test groups (15 splits, 5 paths) as a report next to the 70/30 result: print median, min and 10th-percentile path PFnet. Flag variants whose min path PFnet < 0.9. |
| 7 | Label/evaluate with the triple barrier: profit-take, stop-loss and a vertical time barrier, all scaled to recent volatility. | L811-826 (Eq 30-31), L837-845 (daily vol), L856-870 (Snippet 3.2), L925-928 (vertical barrier) | exit | Backtests record which barrier closed each trade (PT / SL / time / EOD) and report PFnet per exit type. Adding a time barrier or vol-scaled PT to real exits = **USER-APPROVAL**. |
| 8 | Skip events whose volatility target is too small to matter (minRet). | L900-903 (Snippet 3.3) | entry | Report-only first: in backtests, count trades where the ATR-based target < 2x the 0.8% round-trip cost and their PFnet; if those trades are net losers, propose a minRet filter. Turning it on for real entries = **USER-APPROVAL**. |
| 9 | Overlapping trades are not independent samples; weight by average uniqueness (1/concurrency). | L1046-1062 (Snippet 4.1), L1089-1103 (4.2), L1145-1151 (4.4), L386-388 | backtest-validation | When pooling trades across the universe, compute concurrency per bar (same variant, same direction, open at once) and report effective N = sum of average uniqueness next to raw trade count. Significance/CI figures use effective N. |
| 10 | Bootstraps and bagging only help when samples are close to independent (variance falls with 1 - rho); use sequential bootstrap. | L1156-1168 (Snippet 4.5), L2082-2087 (bagging variance vs rho) | backtest-validation | PFnet confidence intervals via bootstrap that resamples by trading day (block) rather than by trade; report the 5th-percentile PFnet. Flag variants whose 5th-percentile PFnet < 1.00. |
| 11 | Markets adapt: decay the weight of old observations (by cumulative uniqueness, not raw time). | L1333-1369 (time decay), L1374-1385 (Snippet 4.11) | regime | The 6-month re-test (`scripts/retest_due.py`) reports PFnet on the last 12 months beside the full-history PFnet and flags variants whose recent PFnet is < 1.00 while full-history is > 1.00. |
| 12 | Size bets from the predicted probability: m = 2Z[z] - 1 with z the test statistic of p vs 1/2; average active bets and discretise to avoid overtrading. | L2876-2899 (Sec 10.3), L2923-2935 (Snippet 10.1), L2946-2970 (avg active), L2986-2993 (discretise) | sizing-risk | Research: fit a meta-label model (side from the variant, size from P(win)) per L954-1004 and backtest sized vs flat-risk PFnet and return/day. Any probability-based sizing of real orders = **USER-APPROVAL**. |
| 13 | Reserve capital for the signal strengthening: size from bet concurrency (CDF of concurrent long minus short bets). | L2842-2865 (Eq 36) | sizing-risk | Report-only: per day, show how many entries were skipped for lack of capital and their subsequent paper PnL vs the entries taken. Changing allocation to keep reserve = **USER-APPROVAL**. |
| 14 | Implied precision / strategy risk: given SL, PT and bet frequency, compute the minimum hit rate for a target SR and the probability the true hit rate is below it. | L5502-5510 (Eq 54), L5535 (Fig 15.1), L5569-5571 (Eq 56), L5608-5625 (binHR), L5641-5657 (binFreq), L5680-5697 (probFailure) | backtest-validation | For every variant: from avg net win (pt), avg net loss (sl, after 0.8% cost) and trades/year, compute binHR for target SR = 1 and P(failure) = P(precision < binHR). Report both; flag P(failure) > 0.05. Small precision shifts (0.50 to 0.55) swing SR hugely at high frequency, so this is the main fragility check. |
| 15 | Judge a strategy by its whole return path: drawdown, time under water, and concentration (HHI) of returns, not hit rate or accuracy. | L5376-5387 (HHI), L5392-5405 (DD and TuW), L2796-2801 (accuracy vs log loss), L5484-5491 (degenerate cases) | process-review | Registry adds max DD, longest time under water, and HHI of positive returns per variant; flag HHI > 0.1 (profit from a few trades) and variants that trade on nearly every bar or almost never (degenerate). |

### Extra AFML process notes (not counted in the 15; for the research backlog)
- Research through backtesting is a listed pitfall; use feature importance (MDA on purged CV) to choose
  indicators before sweeping backtests (L368-396 Table 1.2 row 2, L2349-2382 Snippet 8.3).
- Optimal PT/SL can be found on synthetic O-U paths fitted to the data (half-life tau = -log2/log phi) instead of
  sweeping the historical backtest, which avoids overfitting the exit rule (L3450-3490, L3501-3592, L3611-3647).
- Structural-break tests (CUSUM on recursive residuals, Chu-Stinchcombe-White with b_0.05 = 4.6, SADF) can serve
  as a live alarm when a variant's PnL departs from its backtest process (L6750-6828, L6912-6921). Auto-pausing
  real entries on such an alarm = **USER-APPROVAL**.
- Costs: per-stock spread can be estimated from daily High/Low (Corwin-Schultz) to replace the flat 0.8% for
  illiquid names (L7872-7905); do not embed rebalance costs inside the equity curve or shorts show fictitious
  profit (L625-629).
- Allocation across many wired variants: HRP is more robust than mean-variance or equal weight to both
  idiosyncratic and common shocks (L5748-5752, L6205-6223). Any change to allocation = **USER-APPROVAL**.
- Event-based sampling (CUSUM filter) instead of fixed time bars (L779-789, L377-378).

---

## Summary of USER-APPROVAL items
- b8: #3 gross-exposure cap change, #4 correlation-cluster risk cap, #6 ADV entry cap, #7 auto-unwiring on decay,
  #10 VIX-based size scaling, #14 free-cash/margin buffer on entries.
- b9: #2 DSR as wiring gate, #7 time barrier / vol-scaled PT on real exits, #8 minRet entry filter,
  #12 probability-based sizing, #13 capital reserve allocation; extras: SADF/CUSUM auto-pause, HRP allocation.
- Everything else is report-only or backtest-hygiene and can ship without changing real orders.
