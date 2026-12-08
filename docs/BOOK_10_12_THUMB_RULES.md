# Books 10, 11, 12: rules of thumb, parked ideas and strategy families (B-1893)

User 2026-12-07 21:15 IST: "Read book 10,11,12 too" (same brief as B-1886/B-1887).
- 10. Dark Pools (Scott Patterson), 11. Fooling Some of the People All of the Time (David Einhorn, Bookey summary),
  12. Algorithmic Trading: Winning Strategies and Their Rationale (Ernest Chan).
- Book 12 is byte-identical (same md5) to `docs/Algorithmic Trading byernest chan.pdf`, researched in Oct 2026
  (37 `chan_*` families, 8 `strategy_registry_chan*.py`). Only the gaps were added (`chan2_*`).
- Strategy families: `book1012.py` (unwired research ports, see its docstring), replayed through main by
  `scripts/book1012_main_replay_job.py` on the full NSE universe with the book789 grid (2 params x ATR k 1.5/2.5/4.0
  x fixed/tgt2r/trail x long/short = 612 tags per candle size). Passing cells (pooled PFnet > 1.00) go to View 4,
  real entry gated by View 1 viability.
- Rules tagged NEEDS-USER-APPROVAL change real entries, sizing or exits: none ships without the user's word.
  REPORT-ONLY rules join the B-1890 report-only build.
- `chan2_nifty_rvol_gate` (NIFTY 20-day realised-vol percentile as an India-VIX proxy gate on existing momentum /
  mean-reversion tags) is a gate, not an entry family: it would change real entries, so it is listed for approval,
  not built.

# Part A: books 10 and 11 (Patterson, Einhorn)

## A.2. Not OHLCV-testable (park)

| # | Idea (book) | Data it would need |
|---|---|---|
| P1 | Dark-pool / off-exchange print detection (Ch 3, ~40% of volume dark) | Venue-tagged trade prints; NSE block/bulk-deal windows (partial proxy: NSE bulk/block deal files) |
| P2 | 0+ scalping / queue priority, "being first in the 'Q'" (Ch 4, pp. 94-124) | L2/L3 order book with queue position and exchange order-type semantics |
| P3 | Layering/spoofing detection itself (Trillium, Ch 22) | L3 order add/cancel messages (bars only show the footprint, see 1.3) |
| P4 | Stale-quote pick-off, SOES bandits, Citron (Ch 6) | Multi-dealer quote feed and timestamps; latency arbitrage needs tick data and colocation |
| P5 | Maker-taker rebate capture (Ch 3, 11) | Exchange fee/rebate schedule plus passive fill data; NSE has no retail maker rebate |
| P6 | Dynamic sizing, "exploited market order sizes" (Ch 2) | Displayed size at each price level (depth) |
| P7 | Colocation / microwave / speed edge (Ch 15, 22) | Infrastructure, not data; out of scope for a retail Kotak bot |
| P8 | Big Data signals such as shipping and agricultural output (Kinetic, Ch 23) | Alternative macro datasets mapped to NSE names |
| P9 | AI stock picker buying financials in a panic (Star, Ch 25) | Fundamentals and valuation history; ML pipeline with a strict out-of-sample protocol |
| P10 | Circuit-breaker / halt behaviour (Ch 21) | NSE price-band and market-wide halt history per stock (bars alone cannot tell a band hit from a normal high) |
| P11 | Flash-crash trade busts / nullified trades (Ch 20) | Exchange cancelled-trade records |
| P12 | Retail "dumb money" flow vs informed flow (Ch 14) | Broker or client-category flow; NSE client-category turnover data is a partial proxy |
| P13 | Einhorn forensic accounting: inflated asset valuations, off-balance-sheet entities, earnings recognised early and losses deferred (b11 Ch 2) | Quarterly financial statements, notes, related-party disclosures (screener-type fundamentals) |
| P14 | Regulator investigation / litigation / smear-campaign events (b11 Ch 3) | SEBI orders and news feed with event dates |
| P15 | Short-seller conference catalyst, Sohn presentation (b11 Ch 1) | Dated public short reports for NSE names (event study) |

Parked: 15.

---

## A.3. Thumb rules

| # | Rule | Book line | Tag |
|---|---|---|---|
| T1 | Do not chase speed edges. A signal that needs sub-bar reaction is out of scope; require bar-level edge > 0.8% cost. | "Speed was paramount, speed was everything." (b10 pp. 427-449) | REPORT-ONLY |
| T2 | In backtests, apply extra slippage on bars whose true range is above 2x ATR. Liquidity thins exactly when volatility spikes. | "When markets face liquidity demands these new participants increase spreads and price volatility" (b10 pp. 427-449) | REPORT-ONLY |
| T3 | An SL-M can fill far below the trigger in a vacuum. Size by gap/vacuum risk (stop distance + a shock allowance), not by stop distance alone. | "Everyone tries to sell at the same time and the bids and the buyers ... will disappear." (b10 pp. 427-449) | NEEDS-USER-APPROVAL |
| T4 | Measure before acting: how often did a market-wide intraday shock (NIFTY < -k ATR) recover by the close? Do not add any auto-flatten on index shocks until that is measured. | "the Dow finished down 347 points after tumbling nearly 1,000 points" (b10 pp. 450-468) | REPORT-ONLY |
| T5 | A protective response to a confirmed market-wide crash (e.g. tighten trails on all intraday longs) is a real-exit change. Ship it only after T4 data and a user decision. | "Dude, I think you should flatten out" (b10 pp. 450-468) | NEEDS-USER-APPROVAL |
| T6 | When the broker/exchange reports system issues, treat order state as unknown and reconcile from the broker before acting. | "We are currently experiencing Equity system issues ... please route away." (b10 pp. 450-468) | REPORT-ONLY |
| T7 | Judge a variant by realised P&L, not by model conviction. Flag any live variant whose live PF runs below its backtest band for review. | "The machine was perfect. Trust the machine." / "The problem was, the machine wasn't making money." (b10 pp. 510-533) | REPORT-ONLY |
| T8 | Prefer few inputs. Shrinking the feature set beats adding data. | "The biggest step: shrinking the data set." (b10 pp. 510-533) | REPORT-ONLY |
| T9 | No ML-picked rules without a walk-forward out-of-sample split and registration of every tried variant. | "Machine learning can be disastrous ... in the hands of people who don't know what they are doing." (b10 pp. 553-576) | REPORT-ONLY |
| T10 | Avoid the most crowded ultra-short edges in the most liquid names. A venue full of fast competitors leaves nothing for a slower trader. | "Island was a pool full of sharks devouring one another." (b10 pp. 313-329) | REPORT-ONLY |
| T11 | Liquidity floor: cap order size as a % of the stock's average bar/daily volume so the bot's own order does not move thin names. | Kinetic: "trading small-cap stocks, where a single trade could influence stock prices" (b10 Ch 23 summary) | NEEDS-USER-APPROVAL |
| T12 | Time-of-day behaviour changes. Intraday momentum entries made in the morning may need a tighter trail after ~13:30 IST. Test via `dp_session_shift` first. | "In the morning ... carried higher by momentum; then in the afternoon ... investors cashed in their gains." (b10 pp. 82-93) | NEEDS-USER-APPROVAL |
| T13 | Unexplained repeated losses are a stop-and-diagnose event: attribute every loss day to signal, fill or structure before the next change. | "Failure had never seemed possible. And yet here it was." / "You see, you don't have a bug." (b10 pp. 35-53, 94-124) | REPORT-ONLY |
| T14 | Resting limit orders get adversely selected. Track the fill quality of limit entries vs. market/SL-M entries and report the gap. | "The market had been designed for limit orders." and the Ch 4 limit-order pick-off (b10 pp. 94-124) | REPORT-ONLY |
| T15 | Never raise leverage to lift returns. Leverage turned short-term edges into blow-ups. | "operating with immense leverage, making their practices risky, as seen in the 2008 financial crisis" (b10 Ch 3) | REPORT-ONLY |
| T16 | Do not enter a stock sitting at its exchange price band, because the exit may not be possible. | SEC "mandating the implementation of circuit breakers" (b10 Ch 21) | NEEDS-USER-APPROVAL |
| T17 | A correct short thesis can take a long time to show in price. On the short side, enter on price confirmation, not on the thesis alone, and do not judge it on a short time stop. | "Einhorn's presentation didn't immediately lead to a significant drop" (b11 Ch 1, lines 163-165) | REPORT-ONLY |
| T18 | Do not trade on company-issued news or PR alone; require price/volume confirmation. | "maintain a healthy degree of skepticism, especially when dealing with information presented by companies that have a vested interest in appearing successful" (b11 Ch 6, lines 544-548) | REPORT-ONLY |
| T19 | Treat any data inconsistency (bad bar, DB vs broker mismatch) as a halt-and-reconcile item, never as noise. | "question anomalies and be wary of inconsistencies, as blind trust can lead to devastating financial consequences" (b11 Ch 6, lines 552-554) | REPORT-ONLY |
| T20 | Before wiring, look past the pooled headline: check per-year, per-symbol and per-direction breakdowns for one lucky slice. | "investors to dig deeper than surface appearances or favorable reports" (b11 Ch 6, lines 532-533) | REPORT-ONLY |

Rules: 20 (15 REPORT-ONLY, 5 NEEDS-USER-APPROVAL: T3, T5, T11, T12, T16).

# Part B: book 12 (Chan, gap check)

## B.2. Not OHLCV-testable (park)

| # | Idea (chapter) | Required data |
|---|---|---|
| P1 | True PEAD: trade the open after an earnings release made before the open (Ch7 L6766) | Earnings announcement timestamps (NSE corporate announcements feed, before/after-hours flag) |
| P2 | Drift after other corporate events: guidance, analyst rating changes, same-store sales, M&A (Ch7 L6980-7000) | Machine-readable, event-coded news feed |
| P3 | Index composition change momentum, now intraday (Ch7 L7000-7008) | NSE index reconstitution announcements with timestamps |
| P4 | News-sentiment cross-sectional momentum (RavenPack, Ch6 L6379-6418) | Elementized news + sentiment scores |
| P5 | Mutual-fund flow pressure / fire-sale momentum and front-running (Coval-Stafford, Ch6 L6420-6490) | Quarterly MF holdings + fund flows (AMFI portfolio disclosures) |
| P6 | Cross-sectional ranking by P/E or earnings-estimate change instead of returns (Ch4 L4670-4725) | Fundamentals / consensus estimates history |
| P7 | Order-book imbalance, flipper detection, true stop-hunting HFT (Ch7 L7105-7210) | L2 depth and tick-by-tick trades (signed) |
| P8 | Leading risk gate on India VIX > threshold (Ch8 L7965) - the real version of 1.6 | India VIX daily history |
| P9 | TED spread / high-yield / EM-FX risk indicators (Ch8 L7975-7995) | Rates and credit-spread series, USDINR |
| P10 | Index arbitrage of a basket subset vs index futures; ETF-vs-components cointegrating subset (Ch4 L4300-4520) | Synchronous futures prices + ability to short the basket; multi-leg execution |
| P11 | Johansen-weighted multi-asset cointegrated portfolios (Ch2 L2494-2800, Ch4 Example 4.2) | Simultaneous multi-leg long/short execution; not a per-symbol strategy |
| P12 | Roll-return extraction, calendar spreads, futures-vs-ETF arbitrage, VX/ES (Ch5, Ch6 L6112-6230) | Continuous futures chains with term structure (MCX / NSE F&O) |
| P13 | Khandani-Lo linear long-short weights across the whole universe (Ch4 L4560-4600) | Daily simultaneous long/short of all names; near-duplicate of the tested close-to-close reversion |
| P14 | Macro-release momentum (RBI policy, CPI) for currency/index (Ch7 L7010-7020) | Macro release calendar with timestamps; INR futures |

Parked: 14.

---

## B.3. Thumb rules (16)

| # | Rule | Source passage | Tag |
|---|---|---|---|
| R1 | Never use a bar's own high/low (or day volume) to decide an entry inside that bar; signals computed on the open must use only the open, and late-day decisions only data up to that bar. | Ch1 "Look-ahead Bias" L478-495: "A common example of look-ahead bias is to use a day's high or low price to generate a signal". | REPORT-ONLY |
| R2 | Few parameters, linear rules; prefer models where the look-back is set from a statistic (half-life) over brute-force optimisation. | Ch1 L527-535 "make the model as simple as possible, with as few parameters as possible"; Ch2 L2330-2335 "setting the look-back to equal a small multiple of the half-life is close to optimal". | REPORT-ONLY |
| R3 | Do not tweak a model after looking at out-of-sample results; use cross-validation over several sub-periods and require the edge in each. | Ch1 L508-522 "By doing this we have just turned the out-of-sample data into in-sample data ... consider the idea of cross-validation". | REPORT-ONLY |
| R4 | Do not even backtest ideas with high return but low Sharpe, or with a max drawdown duration longer than can be endured. | Ch1 "When Not to Backtest" L1308-1320. | REPORT-ONLY |
| R5 | Benchmark every long-only variant against buy-and-hold of the same symbol (information ratio), not against zero. | Ch1 L1322-1330 "The appropriate benchmark of a long-only strategy is the return of a buy-and-hold position". | REPORT-ONLY |
| R6 | Use a survivorship-free universe (include delisted NSE symbols); survivorship inflates long-only MR most and deflates short momentum. | Ch1 L691-725; Example 3 L1332-1345. | REPORT-ONLY |
| R7 | Auction prices matter: open/close-based signals must be backtested on the official auction/settlement price (NSE close is a 30-min VWAP), not a single last trade; recorded highs/lows from odd trades exaggerate MR results. | Ch1 L740-765 primary-exchange vs consolidated prices, "you are likely to generate inflated backtest performance". | REPORT-ONLY |
| R8 | Test significance against randomised trades with the same count, direction mix and holding period, not just a t-stat; high-kurtosis returns can make random momentum look profitable. | Ch1 L1085-1100 (Lo, Mamaysky, Wang random-trade method) and L1290-1293. | REPORT-ONLY |
| R9 | Use at most half-Kelly (f = m / s^2, halved); treat full Kelly as an upper bound, not a target. Report Kelly f per variant as a diagnostic. | Ch8 L7393-7432 "routinely deploy a leverage equal to half of what the Kelly formula recommends ... best viewed as an upper bound". | NEEDS-USER-APPROVAL (if ever used for live sizing; report-only as a metric) |
| R10 | For fat-tailed strategy returns, set leverage by maximising simulated or historical compounded growth, and cap it so the simulated max drawdown stays under the allowed limit (halving Kelly does not halve drawdown; Chan needed /7). | Ch8 L7546-7760, Box 8.5. | NEEDS-USER-APPROVAL |
| R11 | CPPI: trade a sub-account of D x equity at the Kelly leverage, reset only at new equity highs; the strategy winds down by itself when the sub-account is gone. Preferred over a whole-strategy drawdown stop. | Ch8 "Constant Proportion Portfolio Insurance" L7764-7865. | NEEDS-USER-APPROVAL |
| R12 | Apply Kelly per strategy, not across the portfolio, so a losing strategy withers quickly rather than being subsidised by winners. | Conclusion L8098-8122. | NEEDS-USER-APPROVAL |
| R13 | Stops cannot protect overnight gaps or suspended markets; size overnight holds for gap risk, not for the stop distance. | Ch8 L7840-7875 "if the prices gap down or up when the market reopens, the stop loss may be executed at a price much worse". | REPORT-ONLY (sizing change would need approval) |
| R14 | On MR strategies place the catastrophic stop beyond the backtest's max adverse excursion so it never fires in backtest but caps a regime change; momentum strategies' stop is the reversed signal itself. | Ch8 L7884-7935 "we should impose a stop loss that is greater than the backtest maximum intraday drawdown". | NEEDS-USER-APPROVAL (changes ATR stop width on real MR entries) |
| R15 | Put a momentum/trend filter on MR entries (e.g. price above its 20-bar MA for buy-on-gap); small drops revert, big news-driven drops do not. | Ch4 L4189-4200 and Key Points L4734 "Imposing momentum filter on mean-reversal strategies typically improves their consistency". | REPORT-ONLY (testable as variant) |
| R16 | Expect momentum drift durations to shrink over time (PEAD went from days to intraday); re-test holding periods on recent data, and expect momentum to underperform for years after a crash. | Ch6 L6538-6560 (Daniel-Moskowitz crashes, "duration ... gets progressively shorter"); Ch7 L6966-6972. | REPORT-ONLY |
| R17 | Regime shifts (rule changes, tick size, crisis) can make old backtests worthless; weight recent post-change data and re-test after every NSE microstructure change. | Ch1 L1395-1420 regime shifts list. | REPORT-ONLY |
| R18 | Single-stock pairs rarely stay cointegrated out of sample; prefer stock vs index/ETF spreads and short holding periods. | Ch4 L3992-4015 "they are seldom cointegrating out-of-sample". | REPORT-ONLY |

Rules: 18 (13 REPORT-ONLY, 5 NEEDS-USER-APPROVAL).
