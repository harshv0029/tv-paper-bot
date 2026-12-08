"""B-1893: books 10/11/12 replay = scripts/book789_main_replay_job.py with BOOKSET=1012 (same universe, grid, costs,
IS/OOS split). Dispatch via sector-rotation-backtest.yml (script=scripts/book1012_main_replay_job.py, tf=<job>,
results=docs/backtest_data/book1012_main_replay_<job>.json)."""
import os
import runpy

os.environ["BOOKSET"] = "1012"
runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "book789_main_replay_job.py"), run_name="__main__")
