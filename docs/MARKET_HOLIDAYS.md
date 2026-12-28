# Market holidays (NSE equity) - plan around these

Source: web search 2026-10-20 (Angel One, ClearTax, Sahi, Upstox, Kotak Neo pages); NSE site not reachable from the sandbox. Confirm against the official NSE circular. All dates IST.

Remaining 2026 weekday closures:
- Tue 20 Oct 2026: Dussehra (today, market closed)
- Tue 10 Nov 2026: Diwali-Balipratipada
- Tue 24 Nov 2026: Prakash Gurpurab Sri Guru Nanak Dev
- Fri 25 Dec 2026: Christmas

Muhurat trading: Diwali Laxmi Pujan is Sun 8 Nov 2026; sources say a special evening session is held that day (one source says Wed 21 Oct, likely wrong). Timings come from the NSE circular.

MCX: segment-specific sessions on some holidays differ; verify before scheduling MCX work.

Planning rules: no entry/exit runs, B-967 live test, post-close health reads or scan checks on a closed day; shift to the next trading day. Holding overnight across a holiday adds a day of gap risk.

## 2027 (B-2216, read 2026-12-28 IST)

NSE weekday closes, circulars NSE/CMTR/78111 and NSE/FAOP/78112 of 22-Dec-2026 (nsearchives.nseindia.com, read through web search, the
site itself is blocked in the sandbox); BSE's notice of the same day has the same 10 days. MCX: circular MCX/TRD/719/2026 of 22-Dec-2026,
NOT read directly, taken from github.com/sucaanalytics-max/mcx-vercel/pull/143 and matched with kcsecurities.com and dhan.co.

| Day | Holiday | NSE, BSE | MCX 09:00-17:00 IST | MCX from 17:00 IST |
|---|---|---|---|---|
| Fri 1 Jan 2027 | New Year | open | open | CLOSED |
| Tue 26 Jan | Republic Day | closed | closed | closed |
| Wed 10 Mar | Id-ul-Fitr | closed | closed | open |
| Mon 22 Mar | Holi | closed | closed | open |
| Fri 26 Mar | Good Friday | closed | closed | closed |
| Wed 14 Apr | Ambedkar Jayanti | closed | closed | open |
| Thu 15 Apr | Ram Navami | closed | closed | open |
| Mon 19 Apr | Mahavir Jayanti | closed | closed | open |
| Mon 17 May | Bakri Id | closed | closed | open |
| Wed 16 Jun | Muharram | closed | closed | open |
| Fri 29 Oct | Diwali Laxmi Pujan | closed, Muhurat session | closed | Muhurat session only |

NOT CONFIRMED yet: the Muhurat times of 29-Oct-2027 (NSE and MCX name them later). Moon-based days can still be moved by a circular.
In the code: NSE_HOLIDAYS_2027, MCX_EVENING_CLOSED (1 Jan), MCX_FULL_HOLIDAYS. The mornings MCX is shut are not in the code: the bot treats
them as open until 17:00, as it did in 2026 (first one 10-Mar-2027).
