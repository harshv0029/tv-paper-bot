# Books 17 to 25: research scripts (B-2359 to B-2365, 1-Jan-2027)
Kept as run, on top of `docs/research/books_13_16` (same engines, same data: exchange settlement and adjusted daily candles 2021-2026).
- `mk.py` writes `ob19.py` / `ev19.py` from ob.py / ev.py: 22 option structures and 6 new entry filters of books 17 and 19. `non19.py`: one position at a time.
  `cand.py`: each winner with 2 profit x 3 stop x 2 time exits. `wired.py`: the 15 View 7 cells through the shipped functions of `fno_book_paper.py`.
- `sig24.py`: book 24's setups. `day24.py`: daily, x trend x 7 stops x 12 exits x 5 holds. `mkintra.py`: the same setups at 5m, 15m and 1h.
  `ctl.py`: against other shares on the same days. `daily24.py`: the 4 View 8 rules. `par24.py`: `oi_washout.setup_lists` against the research (190 of 190).
Results: `docs/backtest_data/b2360_books_20270102.json` (wired), `b2360_option_cells.csv.gz` (60 trades or more), `b2361_price_bar_cells.csv.gz`.
