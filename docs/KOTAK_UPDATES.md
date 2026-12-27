# Kotak API update tracker (B-2221, user 2026-12-26: "Keep a tracker for these updates / On 4pm review on daily basis")

Checked at 16:00 IST every day by the daily review (skill section 2e). One row per Kotak notice or SDK release that can affect
the bot. Never delete a row. Never write account numbers, client code, IP addresses or email links here (public repo).

- SDK in use: kotakneoapi 3.0.13 (live since 2026-12-26 15:48 IST)
- Newest on PyPI: 3.0.13 (2026-10-28)
- Withdrawn by Kotak ("Older Release"): 3.0.0, 3.0.1, 3.0.6, 3.0.7
- Last checked: 2026-12-27 16:02 IST (scheduled run: SDK is the newest; the static IP and SDK emails came again on 27-Dec with the same text; 3 rows open)

## Open
| Notice (IST date) | What Kotak says | Deadline | Effect on the bot | Who | Status |
|---|---|---|---|---|---|
| 2026-12-26 | Static IP removed after the new Trade API terms; add it again (Neo app or web: More, Trade API, the API application, Add IP), accept the terms, then start a new session | before 2026-12-28 09:00 | Orders may be rejected in every category, stops included. Login and reads worked at 15:54 IST, about 2.5 h after the email. 27-Dec: user says the IP is saved again (morning); the same email came again at 14:11 IST, so it may be a bulk reminder or the save may not have registered: user to look at the Trade API page | User | OPEN until the first accepted order on 28-Dec |
| 2026-12-04 to 2026-12-25 (11 emails) | Tech-Savvy Retail Client undertaking for static IP access (NSE circular of 2026-11-20) | 2026-12-25, passed | Not accepted = static IP removed. Not verified whether the user accepted it. 27-Dec: user could not find it; it is only a button in Kotak's emails (latest 25-Dec), told the user where | User | OPEN |
| 2026-12-26 | The old SDK version stops working | 2026-12-28 | Moved to 3.0.13 on 26-Dec; login, funds and holdings verified. Same email again 27-Dec 14:01 IST; 3.0.13 is still the newest | Claude | OPEN until the first real order and live prices on 28-Dec |

## Closed
| Notice (IST date) | What Kotak says | Deadline | Effect on the bot | Closed |
|---|---|---|---|---|
| 2026-11-02 | Lower quantity freeze limits for index futures and options (NIFTY 1,800, BANKNIFTY 900 and others) | 2026-11-02 | None at today's sizes: real index options trade far below 27 lots. Check again before any size increase | 2026-12-26 |
| 2026-09-29, 2026-10-03 | The old price feed is switched off | 2026-10-05 | The bot already used the new feed through the SDK (B-20) | 2026-10-10 |
