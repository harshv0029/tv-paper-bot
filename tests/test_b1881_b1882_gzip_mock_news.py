"""B-1881: responses are gzip-compressed (Render bandwidth bill); B-1882: mock-session headlines are rule news."""
from fastapi.testclient import TestClient
from starlette.middleware.gzip import GZipMiddleware

import main
import news_signals as ns


def test_gzip_is_outermost_so_redaction_sees_plain_json():
    # B-1902: the passive egress meter (counts bytes only, never changes the body) sits outside gzip so it
    # measures what Render actually sends; gzip must still wrap the redaction middleware.
    order = [m.cls for m in main.app.user_middleware]
    assert order[0] is main._EgressMeterMiddleware
    assert order.index(GZipMiddleware) < order.index(main._AccountRedactMiddleware)


def test_large_response_is_gzipped_when_asked():
    r = TestClient(main.app).get("/static/trade-view6.html", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers.get("content-encoding") == "gzip" and "View 6" in r.text


def test_mock_session_headlines_are_rule_news():
    for t in ("NSE to conduct mock trading session on Saturday",
              "NSE to hold mock session on Saturday to test closing auction",
              "BSE, NSE mock drill on December 5 from DR site"):
        assert "holidays" in ns.rule_topics(t), t
    assert ns.rule_topics("Nifty holds gains as banks rally") == []
