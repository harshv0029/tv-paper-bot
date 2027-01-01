# Books 21 and 26 to 68: rules of thumb and what the tests said (B-2373, 2027-01-02)

How they were read: the text of every page was taken out (10 scans through text recognition) and searched page by page for rules with an entry, an exit, a level or a number; the pages
that hold rules were then read. They were not read cover to cover, and charts inside scans were not read. 105 coded rules, long and short, each with stops of 0.5 to 4 ATR, 11 exits and holds of 3 to 20
sessions: 110,000 cells on stock futures, 14,600 on shares, 117,000 inside the day, about 20,000 on the indices. With that many cells some look good by luck, so a rule was built only when it is above 1 in both
halves and without its best trades, and beats other shares on the same days (stocks) or earns on both indices.
Scripts: `docs/research/books_26_68/`. Best cell of every rule, pass or fail: `docs/backtest_data/b2375_best_cells.csv.gz`.

| Book | Rules tested | Best result after costs | Built |
|---|---|---|---|
| 26 Fibonacci for the Active Trader, 47 Fischer | pullbacks of 30 to 85%, extension reversals, dip under the 200-day average | pullbacks 1.0 to 1.3, no better than other shares; the 200-day dip 1.39 | the 200-day dip |
| 27, 54 Arms | power box, pullback after it, breakaway gap, ease of movement, volume averages | 1.2 to 1.5, no better than other shares; the volume-average cross, short, 1.33 | the short |
| 31 Pring | outside day, inside day, two-bar reversal | outside day 1.68 | outside day |
| 32 First Pull Back | first pullback after a breakout | 1.48, no better than other shares | no |
| 33 Kaufman | breakouts, two averages, run and thrust days, volatility system, stochastic, MACD | stocks 1.2 to 1.5, no better than others; stochastic on the indices 1.7 to 3.6 | index, both ways |
| 34, 35 Volman | double doji, first break, block break | under 1 on 5m and 15m, no edge on daily | no |
| 38 Morris | six candle patterns with the stochastic filter, three gaps | three gaps down 1.97; the patterns no better than others | three gaps |
| 39 Brock, Lakonishok, LeBaron | five average pairs, three range breaks, with and without the 1% band | 5 over 150 days: 1.44 long, 1.39 short; the rest no better than others | both |
| 43 DraKoln, 62 Kroll, 64 Algorithmic Trading | 50-day cross, three-average line-ups, RSI 50, average slopes | stocks no better than others; the slope turn on the indices, short, 1.36 and 1.39 | the index short |
| 45 Oz, 49 Darvas, 53 American Hedge Fund, 56 O'Neil | 52-week highs, boxes, bases on volume, dips | 1.1 to 1.33, no better than other rising shares | no |
| 46 Stevens | MACD and RSI divergence | shares 1.47 and 1.48; indices 2.9 and 4.0 on about 30 trades each | yes |
| 57 Abraham | 20-day breakout, two-bar-high entry after a pullback | pullback 1.40 | pullback |
| 58 Goodwin, 44 Angell | 28 index rules | 6-day reversal 1.34 and 1.61, RSI 8 with falling US yield 2.07 and 2.17, Wednesday gap short 1.56 (NIFTY only) | those three |
| 59 Attacking Currency Trends | 100-bar average, flat average, 38% hold | close back over the 100-day average 1.84 | yes |
| 60 Gujral | 5/8/13, ADX 30, stochastics, 2B, three-bar, 3% days, gap fills, last-hour trade | gap down filled 1.84, 3% day to a 20-day high 1.39, failed high on the indices 1.29 and 1.31 | those three |
| 61, 68 Brooks | 14 setups (high 2, wedge, ii, 20 gap bars, climax, spikes) | first touch of the 20-day average 1.61, failed breakdown 1.38, double bottom 1.37; under 1 inside the day | those three, and the low 2 short on the indices |
| 65 Binary & Forex | inside-bar break, pin bar, engulfing, stochastic with Bollinger | stochastic with Bollinger 1.54, pin bar short 1.33 | both |
| 66 Tsay | the day after a fall of 2.5% or 5% | 1.4 to 2.0 | yes |
| 67 Financial Astrology | new and full moon | days 25.5 to 27.5 of the moon: indices short in a rising market 1.70 and 1.77, long in a falling one 3.1 and 3.6 on under 60 trades | yes, see below |
| 36, 42 Commodities | contango and backwardation | tested before (B-2255) | no |
| 37 Point and Figure | tested in October | | no |
| 52 Fast Stocks | value and growth screens | no past fundamentals in the store | not testable |
| 21, 28, 30, 50, 63 | accounting, Indian financial system, modelling | no trading rule | |
| 29, 40, 41, 48, 51, 55 | stories, risk, psychology, mathematics, quotations, basics | no rule with a level | |

What did not hold
- Inside the day nothing survives: of 22,000 cells on 5-minute candles 0.5% are above 1; on 15-minute 3%; on hourly, out the same day, 4%.
- Gujral's last-hour trade ("80% of the time 2% by the next morning"): 2% was reached on 6% of 2,727 trades. Sold at the next open it makes 1.59 at futures cost, 0.32 at share cost (B-2379).
- Buying a share that fell 5% within an hour shows 2.3 at share cost, but without five market-crash days it is 0.86 (B-2378). Averages over trades hide that; always count by day.

Caution
- The sky has no known reason to move NIFTY. The moon rules passed the same tests as the others, and the days next to the chosen ones are good too, but some rules pass such tests by luck.
- Several index rules rest on 19 to 60 trades in 18 years. The bot's own limit of 30 trades refuses two of them for real money.
- Today's stock list was used for all years, so the share numbers look better than they were.

## Still open (B-2381, 2027-01-02)
Not every possible variant has been tested. First looks at 4-hour and weekly candles and at commodities are in B-2382 and B-2383 and need their controls. Not tested yet: the books' own ways out (half at a
target, a stop under each bar, the opposite signal), neighbouring indicator lengths, and patterns drawn by eye. No data: tick charts, past company results, more than four months of 5- and 15-minute candles.
