# Books 13 to 16: rules of thumb and what the tests said (B-2351, 2027-01-01)

13. Trade Options Online (Fontanills), 14. Price Action Trading (Eykyn), 15. FT Guide to Options (Jordan), 16. The Options Edge (Gallacher).
Book 14 was read nearly in full; 13, 15 and 16 for their strategy chapters and rules. Scripts: `docs/research/books_13_16/`.

| Rule in the book | Tested on | Result | In the bot |
|---|---|---|---|
| 13/15: ratio put spread, ladder, for a slow fall | 4 indices, 2021-26 | 1.24 to 2.63 | paper, View 7 |
| 13/15: collar and covered call | same | 1.53, 1.39 | paper, View 7 |
| 13/15: reverse iron butterfly (buy the straddle, sell the wings), out at half the cost either way | same | 1.22 (the sold iron butterfly loses: 0.71) | View 7 |
| 16: sell straddles and strangles, defend with a future | same | 1.28 to 1.54 (0.82 without) | paper, View 7 |
| 16: sell only when implied volatility is above the market's | same | small help | as a filter |
| 13/15: calendars, diagonals, condors, butterflies, backspreads, bought straddles | same | 0.6 to 1.16 | no |
| 14: failed spike and two-bar reversal at a level, daily candles | 277 F&O shares, 2021-26 | 1.30 short, 1.56 long | paper, View 8 |
| 14: the same and its other patterns inside the day | 250 shares, 5m, 15m, 1h | fail after costs | no |
| 14: stand aside around first-Friday news | no event calendar | not testable | no |

Real money since 2-Jan-2027 inside every limit: B-2367 to B-2369.

Rules to keep: never sell an option that one gap can ruin without knowing that loss; half the premium is enough; judge a position once a day, not on every tick; a level matters more than the candle.
