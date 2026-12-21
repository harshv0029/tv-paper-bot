"""B-2071 (user 2026-12-21): a late weekly universe-refresh commit must not restart Render during the MCX session either
(21-Dec: crons set for 08:30 IST ran ~7 h late and restarted Render at 15:39 and 15:54 IST)."""
from pathlib import Path

import pytest

WF = Path(__file__).resolve().parent.parent / ".github" / "workflows"


@pytest.mark.parametrize("name", ["refresh-nse-universe.yml", "refresh-nifty200-universe.yml"])
def test_skip_render_window_covers_mcx_close(name):
    src = (WF / name).read_text()
    assert '[ "$HM" -le 2330 ]' in src
    assert '[ "$HM" -le 1535 ]' not in src
    assert 'SKIP=" [skip render]"' in src
