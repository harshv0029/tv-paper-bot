# Books 13 to 16: research scripts (B-2351 to B-2355, 1-Jan-2027)
Kept as run. They read the shared store's local copy (`.market_data_cache`) and keep their pickles in `/dev/shm/bk`.
- `ob.py <SYM>`: prices 37 option structures (books 13, 15, 16) every day, exchange settlement 2021-2026. `ev.py`: 18 market filters x 14 exits x 6 expiries.
  `pool.py`: the four indices pooled. `non.py`: one position at a time. `gal.py`: book 16's futures hedge. `wired.py`: the 12 View 7 cells replayed
  with the shipped functions of `fno_book_paper.py`.
- `pa.py <5m|15m|1h>`: book 14's patterns inside the day. `daily_sweep.py` / `daily.py`: on daily candles (they need `base.py`'s frames: the F&O
  stocks' adjusted daily bars with ATR14, `docs/research` of 1-Jan-2027 uses the same loader).
Results: `docs/backtest_data/b2352_books_20270101.json` (wired), `b2352_option_cells.csv.gz`, `b2353_price_action_cells.csv.gz` (every cell).
