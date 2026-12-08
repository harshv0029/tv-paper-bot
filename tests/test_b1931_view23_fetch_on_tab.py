"""B-1931 (user 2026-12-08): View 2 and View 3 fetch data only while their tab is on screen (first click loads them)."""
import os

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")


def _read(name):
    return open(os.path.join(ROOT, name), encoding="utf-8").read()


def test_views_2_and_3_poll_only_when_their_tab_is_on():
    for f in ("trade-view2.html", "trade-view3.html"):
        s = _read(f)
        assert 'fr.classList.contains("on")' in s and "function tick()" in s
        assert "\nrefresh();\n" not in s  # no unconditional fetch at load
        assert "setInterval(tick, 15000)" in s and '"tabshown"' in s


def test_tabs_page_loads_lazily_and_tells_the_view_it_is_shown():
    s = _read("trade-view-tabs.html")
    assert 'if (on && !f.src) f.src = f.dataset.src' in s  # iframe src set only on the first click
    assert 'data-src="/trade-view2"' in s and 'data-src="/trade-view3"' in s and ' src="/trade-view2"' not in s
    assert 'postMessage("tabshown", location.origin)' in s
