"""view_speed.py: every trade view route and its data calls exist in main.py (a renamed endpoint must not go stale)."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))


def test_routes_exist():
    import view_speed
    src = open(os.path.join(ROOT, "main.py")).read()
    for page, calls in view_speed.VIEWS.values():
        for p in [page] + calls:
            assert f'@app.get("{p.split("?")[0]}"' in src, p
