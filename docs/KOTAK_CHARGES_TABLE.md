# Kotak real-money charges, by category (B-2051)

This is the reference table for what Kotak actually charges this account, category by category.
Code and reviews use it as the reference (`docs/kotak_charges_table.json` holds the same rates for code).
When a contract note or ledger disagrees with a row, update the row first (with the evidence), then the code.

**Source:** every Kotak digitally signed contract note (63 notes, 29-Jun-2026 to 17-Dec-2026) and every weekly
ledger (36 weeks, 06-Apr-2026 to 12-Dec-2026), read 2026-12-18 IST. No account identifiers are kept.

## Rates per category

"Kotak observed" is measured from the contract notes. "Bot uses" is `_CHARGE_RATES` / `_estimate_statutory_charges_inr`
(main.py:~30285) and `DP_CHARGE_PER_SELL_INR` (main.py:~32563). "Gap" marks a row where the bot differs from Kotak.

| Category | Component | Kotak observed | Bot uses | Gap |
|---|---|---|---|---|
| All | Brokerage (normal bot orders) | Rs 0 (paisa rounding, Rs 0.01 per segment-day) | excluded (0) | none |
| All | GST | 18% of (brokerage + exchange + SEBI) | 18% of (exchange + SEBI) | none while brokerage is 0 |
| All | SEBI fee | 0.0001% of turnover (rounded per day) | 0.0001% | none |
| Equity intraday (MIS) | STT | 0.025% of sell value | 0.025% | none |
| Equity intraday (MIS) | Exchange txn | 0.00307% of turnover (measured 0.00310%) | 0.00297% | small: bot under by 0.0001% (NSE IPFT) |
| Equity intraday (MIS) | Stamp | 0.003% of buy value, rounded to whole rupees | 0.003% | none (rounding) |
| Equity delivery (CNC) | STT | 0.1% of buy and sell value, whole rupees per scrip | 0.1% both sides | none |
| Equity delivery (CNC) | Exchange txn | 0.00307% of turnover | 0.00297% | small |
| Equity delivery (CNC) | Stamp | 0.015% of buy value | 0.015% | none |
| Equity delivery (CNC) | DP charge | Rs 23.60 per scrip per sell day (ledger to 24-Dec-2026: 88 x 23.60 = Rs 2,076.80, every share sale day matched) | Rs 23.60 | none |
| ETF delivery (CNC) | DP charge | none on all 5 ETF sales (10-Sep to 27-Oct-2026: midcap, silver, gold, bond, 5-year bond) | Rs 23.60 | bot over-counts on ETFs |
| Equity intraday | Kotak 15:05 IST square-off | 2.5% brokerage on the square-off order (DABUR 30-Oct Rs 9.18, BANKINDIA 27-Nov Rs 19.59) | avoided: shorts covered before 15:05 (main.py:~15717) | none if the bot exits first |
| Index options (NSE: NIFTY) | STT | **0.15% of sell premium** (measured 0.150%) | **0.10%** | **bot under-counts by a third** |
| Index options (NSE) | Exchange txn | 0.0355% of premium turnover | 0.03503% | small |
| Index options (BSE: SENSEX) | STT | 0.15% of sell premium | 0.10% | **under** |
| Index options (BSE: SENSEX) | Exchange txn | **0.0325%** of premium turnover | 0.03503% | bot over by 0.0025% |
| Stock options (NSE: JIOFIN, TITAN, SIEMENS) | STT | 0.15% of sell premium | 0.10% | **under** |
| Stock options (NSE) | Exchange txn | 0.0355% of premium turnover | 0.03503% | small |
| Options (all) | Stamp | 0.003% of buy premium, whole rupees | 0.003% | none (rounding) |
| Options | Brokerage on an order placed outside the bot | Rs 10 flat per order (NIFTY 29-Jun 15:00; SIEMENS PE sell 17-Dec 10:32, journalled "UNLOGGED") | 0 | applies only to orders not placed by the bot |
| Equity (Sep-2026 only) | Brokerage | 0.05% on 89 trades (Rs 23.70), none since 01-Oct | 0 | historical; plan changed |
| Stock/index futures | all | no futures trades in any contract note | STT 0.02%, exch 0.00173%, stamp 0.002% | **not verified** |
| MCX options (NATGASMINI, 4 round trips 18 to 28-Dec-2026) | all | CTT 0.05% of sell value (Rs 17.00); exchange + SEBI + stamp 0.043% of turnover; brokerage 0; GST 18% (Tax P&L and transaction statement, equal to the ledger) | CTT 0.05%, exch per table | none on CTT |
| MCX futures | all | no trades yet | CTT 0.01%, exch per table | **not verified** |

## Totals paid, 07-Sep-2026 to 17-Dec-2026 (bot era)

| Component | Equity (61 days) | F&O (7 days) | Total |
|---|---|---|---|
| STT | 283.00 | 171.00 | 454.00 |
| Exchange txn | 28.94 | 76.82 | 105.76 |
| SEBI | 0.56 | 0.24 | 0.80 |
| Stamp | 23.00 | 3.00 | 26.00 |
| GST | 14.70 | 15.62 | 30.32 |
| Brokerage | 52.99 | 10.06 | 63.05 |
| DP (ledger JV) | 1,888.00 | 0 | 1,888.00 |
| **Total** | **2,291.19** | **276.74** | **2,567.93** |

DP charges are 73% of everything paid. They come from selling many small delivery holdings, one Rs 23.60 per scrip per day.

## Money in and out (weekly ledgers)

- Every deposit and payout since 04-Sep-2026 matches `docs/real_fund_flows.json` exactly.
- Before September: 06-Apr opening credit Rs 10,832.75, paid out by Kotak's quarterly settlement 18-Apr;
  29-Jun deposits Rs 3,800 and a NIFTY option bought for Rs 3,780 (30-Jun bill Rs 3,783.38; its outcome is in the 30-Jun note, not yet read); 04-Jul settlement payout Rs 16.62.
  These are before the bot traded real money and are not in `real_fund_flows.json`.
- Ledger chain since 06-Apr closes at Rs 30,867.41 on 12-Dec. Rs 0.10 between the parsed rows and the closing
  balance is not yet explained.

## How to update

1. Read the new contract note or ledger (PAN-locked: the PAN is given at run time, never stored).
2. If a component differs from its row, edit the row with the date and evidence, then change `docs/kotak_charges_table.json`.
3. Code changes follow the two-step permission rule (ask before the change, ask again before commit).
