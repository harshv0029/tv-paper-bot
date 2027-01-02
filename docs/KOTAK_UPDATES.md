# Kotak API update tracker (B-2221, user 2026-12-26: "Keep a tracker for these updates / On 4pm review on daily basis")

Checked at 16:00 IST every day by the daily review (skill section 2e). One row per Kotak notice or SDK release that can affect
the bot. Never delete a row. Never write account numbers, client code, IP addresses or email links here (public repo).

- SDK in use: kotakneoapi 3.0.13 (live since 2026-12-26 15:48 IST)
- Newest on PyPI: 3.0.15 (2026-12-31); 3.0.13 is still on its list of supported versions (B-2342)
- Withdrawn by Kotak ("Older Release"): 3.0.0, 3.0.1, 3.0.6, 3.0.7
- Last checked: 2027-01-02 16:00 IST (SDK unchanged, 3.0.13 not withdrawn; no new API notice; one payout of 2027-01-01 added to the fund flows, B-2398; 3 rows open)

## Open
| Notice (IST date) | What Kotak says | Deadline | Effect on the bot | Who | Status |
|---|---|---|---|---|---|
| 2027-01-01 (email 10:15 IST) | Revised Risk Management Policy, 7 pages, in force from 2027-01-01 | 2027-01-01 | Not verified: the site is blocked from the cloud session and search engines only have older text. Known from older pages: forced square-off of same-day trades from about 15:20 IST, a fee per order the broker closes itself. Our trades close before that. Read the PDF when the user shares it (B-2356) | user + Claude | OPEN |
| 2026-12-31 (PyPI) | SDK 3.0.15: new web library, price-feed reconnect leak fixed, closing-auction fields | none | None now: 3.0.13 is supported. Upgrade only after the 7-step check (B-2342) | Claude | OPEN |
| 2026-12-04 to 2026-12-25 (11 emails) | Tech-Savvy Retail Client undertaking for static IP access (NSE circular of 2026-11-20) | 2026-12-25, passed | Not accepted = static IP removed. Not verified whether the user accepted it. 27-Dec: user could not find it; it is only a button in Kotak's emails (latest 25-Dec), told the user where . Orders still work on 28-Dec | User | OPEN |

## Closed
| Notice (IST date) | What Kotak says | Deadline | Effect on the bot | Closed |
|---|---|---|---|---|
| 2026-12-26 | Static IP removed after the new Trade API terms; add it again | before 2026-12-28 09:00 | None now: user added the IP on 27-Dec; Kotak accepted three stop orders at 09:15 IST and one market sell at 09:19 IST on 28-Dec | 2026-12-28 |
| 2026-12-26 | The old SDK version stops working | 2026-12-28 | None: 3.0.13 placed, cancelled and filled real orders on 28-Dec, and live ticks arrived at the 09:15 IST open | 2026-12-28 |
| 2026-11-02 | Lower quantity freeze limits for index futures and options (NIFTY 1,800, BANKNIFTY 900 and others) | 2026-11-02 | None at today's sizes: real index options trade far below 27 lots. Check again before any size increase | 2026-12-26 |
| 2026-09-29, 2026-10-03 | The old price feed is switched off | 2026-10-05 | The bot already used the new feed through the SDK (B-20) | 2026-10-10 |
