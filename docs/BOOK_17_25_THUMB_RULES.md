# Books 17 to 25: rules of thumb and what the tests said (B-2359, 2027-01-01)

17. Create Your Own Hedge Fund (Wolfinger), 18. Technical Analysis of the Financial Markets (Murphy), 19. Commodity Options (Garner, Brittain), 20. Market Neutral Strategies (Jacobs, Levy),
22. Hedge Funds for Dummies, 23. Learn to Earn (Lynch), 24. How to Trade the Highest Probability Opportunities (Kennedy), 25. Trading in the Zone (Douglas). No book 21 was uploaded.
Book 24 was read in full; 17, 19, 20, 22, 23 and 25 by searching for their rules, not cover to cover. 18 was read and tested in October (B-11 to B-36 rows). Scripts: `docs/research/books_17_25/`.

| Rule in the book | Tested on | Result after costs | In the bot |
|---|---|---|---|
| 17: sell puts on an index you would hold | 4 indices, 2021-26 | 1.59 to 2.43 with a stop | paper, View 7 |
| 17: covered calls, in the money | same | 1.88 to 2.01 | paper, View 7 |
| 17: own it with a protective put | same | 1.41 | paper, View 7 |
| 19: spread paid for with a naked leg, call ratio with a sold put | same | 1.26 to 1.62 | paper, View 7 |
| 19: trade the extremes (60-day low or high), stochastic turns | same | little help: 1.11 against 1.03 on every day | no |
| 19: bear versions, synthetic puts, sold calls | same | 0.67 to 1.1 | no |
| 24: bar that opens and closes at one end, daily | 277 F&O shares, 2021-26 | 1.58 long, 1.52 short | paper, View 8 |
| 24: failed new low, popgun, daily | same | 1.55 long, 1.13 short | paper, View 8 |
| 24: inside bars, arrow, key reversals, zone, island, critical level | same | no better than other shares that day | no |
| 24: all of them inside the day | 250 shares, 5m, 15m, 1h | best 1.0 to 1.5 on 59 days, 0.3 to 0.7 at 0.35% | no |
| 25: scale out in thirds | book 24's setups | no better than one exit | no |
| 20, 22: pairs, market neutral | tested 23-Dec (B-443, B-444, B-2149) | fail | no |
| 20, 22: merger arbitrage, convertibles, bonds | no deal or bond data | not testable | no |
| 23: buy good companies and wait | years, no past fundamentals | not testable | no |

Rules to keep: judge a rule over its next 20 trades, not one (25); know the loss before entering (25); sell options after the big move, not before it (19).
Caution: nearly every option winner gains when the index rises, and it rose over most of 2021-2026. Just holding the index future over the same days made 1.25 to 1.58.
