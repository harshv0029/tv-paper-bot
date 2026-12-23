"""B-1932 / B-2086: every xdist worker must have its own test DB. The controller loads tests/conftest.py first and its
DB_PATH is inherited by the workers, so a "keep an explicit DB_PATH" rule makes them all share the controller's file and
one worker's saved viable-stack row flips the entry gate in another worker's test."""
import os

import pytest


def test_worker_does_not_use_the_controllers_db():
    if not os.environ.get("PYTEST_XDIST_WORKER"):
        pytest.skip("not an xdist worker")
    name = os.path.basename(os.environ.get("DB_PATH", ""))
    assert not name.startswith("tvpb_test_main_"), f"worker shares the controller's test DB: {name}"


def test_no_test_starts_the_real_app_on_the_common_db():
    """`with TestClient(main.app)` runs the app's startup, whose git restore writes the owner's live View 1 stack into the
    test DB and leaves it there for every later test. Use TestClient(main.app).get(...) without `with`."""
    import pathlib
    import re
    pat = re.compile(r"^\s*with TestClient\((main|m)\.app", re.M)
    bad = [f.name for f in pathlib.Path(__file__).parent.glob("test_*.py") if pat.search(f.read_text())]
    assert not bad, bad
