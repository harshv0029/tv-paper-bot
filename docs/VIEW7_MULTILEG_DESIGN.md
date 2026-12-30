# View 7: multi-leg index options (PAPER ONLY) - design (B-1801, user 2026-12-01)

User 2026-12-01: "Start creating view 7 for multi leg option trading paper only. Using some internet research using
the variables of view 6. And create similar items for view 7 as it is done for view 6."

Paper only: no real order path, no kill switch, no real sizing. Category `options_multi` (TradeCategory), its own
session entry in `_CATEGORY_SESSIONS` if missing.

## Research (2026-12-01)
- No published intraday multi-leg backtests with numbers were found; sources give mechanics and templates only.
  View 7 must earn its evidence on its own paper data, as View 6 does.
- Debit (bull call / bear put) spread: the sold leg cuts cost and offsets theta/IV drop; caps the upside.
  ([Zerodha Varsity](https://zerodha.com/varsity/chapter/bull-call-spread/),
  [Upstox single leg vs strategies](https://upstox.com/market-talk/trade-guide-single-leg-option-buying-vs-option-strategies/))
- Iron fly template: sell ATM CE+PE, buy wings ~3 strikes out, 09:20-15:15 nearest weekly
  ([TradesViz Nifty iron fly](https://www.tradesviz.com/options-backtests/nifty-iron-fly/)); expiry-day straddle at 09:20
  is the common starting test ([AlgoTest all-index expiry](https://algotest.in/blog/all-index-expiry-day/)).
- NIFTY weekly expiry moved Thursday -> Tuesday from Sep 2025: test the periods apart. MIDCPNIFTY pins weakly: results
  do not transfer across indices ([niftytrader](https://www.niftytrader.in/options-trading-backtesting/midcpnifty)).
- Premium-confirmed entries (straddle chart breakout, ORB on the premium) from the B-1798 research carry over.

## Today's View 6 evidence that shapes View 7 (B-1798 analysis, 213 closes)
- 133 entries never rose 1% (entry is the leak) -> spreads cut the cost of a wrong entry; straddles drop direction.
- Cheap legs (< Rs50) +17.8% avg; >= Rs300 -1.2% -> debit spreads turn an expensive ATM into a cheaper position.
- 12:xx entries best; 09:xx and after 13:00 negative -> 10:00-13:00 window knob.

## Structures (each built from View 6's ATM +-10 + top-5 legs and View 6's signals)
| Code | Structure | Legs | Entry | Risk |
|---|---|---|---|---|
| dspread{k} | Debit vertical in the View 6 signal direction | buy the View 6 leg, sell the same-type leg k strikes further OTM (k = 2, 4) | View 6 signal fires | defined (net debit) |
| lstrad | Long ATM straddle | buy ATM CE + ATM PE | combined premium breaks its own 15-min high (brk15) | defined (debit) |
| lstrang{k} | Long strangle | buy CE k strikes OTM + PE k strikes OTM (k = 2) | same as lstrad | defined |
| ifly{w} | Iron butterfly | sell ATM CE + PE, buy CE/PE w strikes out (w = 3) | 10:00-13:00, index day move small, combined ATM premium below its 15-min high (decay) | defined (wing width - credit) |

## Variables reused from View 6 (knobs)
signal family (`mom5m15m_idxdir_delta_ivatm`, `trendday_nobreadth_pullback5m_delta_ivrel`), `lev40`, premium cap
(`prem150` on the net debit), `1000to1300`, `weekly` (NIFTY + SENSEX), `expday`, `brk15`, exits
`trail2/trail5` (on the position's net value), `tgt12`, `hold15/hold30`. Iron fly exits: profit = 30% of credit,
loss = 1x credit, hold 60, out by 15:10.

## Variant naming
`fno_multileg__<structure>_<signal>[_<knobs>]__<dir>__5m__<exit>__v1` (dir = `debit_long`, `neutral_long`,
`neutral_short`). Display name `<roll>_MULTI_<tag>`, roll by age, append-only `docs/view7_rolls.json` (B-1800 pattern).
First grid: ~16 variants (dspread2/dspread4 x 2 signals x trail2_hold15/trail5_hold30; lstrad, lstrang2 x brk15 x
trail5_hold30 / tgt12_hold30; ifly3 x all/expday/weekly).

## Items, mirroring View 6
1. Engine `_fno_ml_step` on the View 6 snapshot (no new fetch), one paper position per variant, legs priced from the
   same quotes; net P&L after the 0.8% cost model applied per leg on its own turnover.
2. Table `fno_ml_paper_trades` (legs JSON, net entry/exit, peak, stop, reasons) + scan log; Upstash generic mirror,
   git archive export endpoint, restore-on-wipe tests.
3. `/fno-ml-paper` (state, per-variant totals, min/max capital = margin-free debit or wing risk), `/fno-ml-paper-export`.
4. Page `/trade-view7`: open positions with each leg, recent trades, "why", Daily net P&L by variant matrix (sortable,
   Viable + Rank columns), its own viability rule (slots, same 5 KPIs; definition only, paper).
5. Registry `strategy_registry_b1801.py` (RESEARCH, OPTIONS_MULTI), results log regenerated, learnings entry.
6. Health counters and scheduler hook beside `_fno_momo_tick_hook` (never raises).

## Stages (2 + 3 built 2026-12-01)
1. This design + backlog row (done 2026-12-01).
2. Engine + table + mirror + endpoints + tests.
3. Page + viability + roll names + registry/docs; full suite; commit; deploy on the user's word.

## Sold strangles with the 3x adjustment (B-2252, user 2026-12-29)
`fno_strangle_paper.py`, structure `sstrang`, four separate PAPER strategies: weekly, monthly (sold 10 sessions before expiry),
weekly call + monthly put, weekly + monthly together. Sell a call and a put at about 0.2% of the index each, entry 15:00-15:12 IST
on the cycle's entry day. Every 3 minutes: when one leg is worth 3x the other, book the cheap leg and sell a new one on that side at
the expensive leg's premium; stop at a loss of 2x the premium collected; out at 15:10 IST on expiry day. Rows are held over days in
View 7's own table, and View 7's same-day rules skip them. Prices come from Kotak's read-only quotes. The loss is NOT capped, so
there is no path to real money. Backtest and limits: docs/STRATEGY_LEARNINGS.md, 2026-12-29.

## Ratio spreads, buy 1 / sell 1 / sell 3 (B-2257, user 2026-12-29)
`fno_ratio_paper.py`, structure `ratio3`, three strategies: puts on NIFTY and SENSEX 3 sessions before the weekly expiry (bought strike 1%
below the index), NIFTY calls 3 sessions before (at the index), SENSEX calls 4 sessions before (0.5% above). The sold strikes are 0.6%
and 1.6% further out. Entry 15:00-15:12 IST, out when the index reaches the break-even beyond the 3 sold strikes (checked every minute),
else 15:10 IST on expiry day. The real side is `fo_ratio_real.py`: one set, only inside the 1% risk, daily loss room, margin and
viability checks. The loss past the break-even is NOT capped: an overnight gap can cost several times the planned loss.

## Weekly option sales (B-2258, user 2026-12-29)
`fno_optsale_paper.py`, structure `osale`, three strategies: NIFTY call 3 sessions before the weekly expiry, SENSEX call on the previous
expiry day, NIFTY put 2 sessions before. One option worth about 0.1% of the index, sold 15:00-15:12 IST. Out at 3x the premium; once it
is worth half or less in the last 15 minutes of a day the stop comes down to 1.5x; else 15:10 IST on expiry day. The real side is
`fo_optsale_real.py`: one lot, stop resting at Kotak, only inside the 1% risk, daily loss room, margin and viability checks.

## Stock strangles (B-2259, user 2026-12-30)
`fno_stkstrangle_paper.py`, structure `stkstr`, one strategy: 10 sessions before the monthly expiry sell a stock's call and put, each worth
about 0.2% of the share price (14:45-15:12 IST), for the 60 stocks with the most option contracts traded in the year before (NAMES, refresh
each January). Stop at a loss of 2x the premium collected, looked at every minute; the 3x adjustment once a day from 15:00; confirmed news
on the stock closes it and keeps a new one out; out at 15:10 IST four sessions before expiry, ahead of the physical-delivery days. The real
side is `fo_strangle_real.py`, the same as the index strangles': one lot, a stop resting at Kotak on each leg, every limit unchanged.
