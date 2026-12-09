"""B-1935 (user 2026-12-09): Telegram card: Symbol + Reason bold (HTML), PFnet + holding days under the strategy,
an executed card green; new fields never trigger a resend of an already-sent card; plain sends are HTML-escaped."""
import main
import telegram_notify as tg


def test_bold_symbol_reason_and_stats_order():
    txt = tg.card_text({"strategy": "s<1>", "pfnet": 1.4567, "hold_days": 3.25, "symbol": "BHEL.NS",
                        "executed": False, "reason": "sized 0 & capped"}, is_new=True)
    lines = txt.split("\n")
    i = lines.index("Strategy: s&lt;1&gt;")
    assert lines[i + 1] == "PFnet: 1.46" and lines[i + 2].startswith("Holding days: 3.")
    assert "Symbol: <b>BHEL.NS</b>" in txt and "Reason: <b>sized 0 &amp; capped</b>" in txt
    assert tg.GREEN not in txt


def test_executed_card_every_line_green():
    txt = tg.card_text({"strategy": "s", "symbol": "X", "executed": True, "entry": 10}, is_new=True)
    assert all(x.startswith(tg.GREEN + " ") for x in txt.split("\n"))
    assert "PFnet: -" in txt


def test_new_fields_are_not_changes_for_old_cards():
    old = {k: v for k, v in tg.norm({"strategy": "s", "symbol": "X", "executed": True}).items()
           if k not in ("pfnet", "hold_days")}
    assert tg.diff(old, tg.norm({"strategy": "s", "symbol": "X", "executed": True, "pfnet": 1.3, "hold_days": 2})) == []


def test_plain_send_is_escaped(monkeypatch):
    monkeypatch.setattr(tg, "enabled", lambda: True)
    monkeypatch.setattr(tg, "_THREAD", [type("T", (), {"is_alive": lambda self: True})()])
    while not tg._Q.empty():
        tg._Q.get_nowait()
    assert tg.send("rss <= 85% & ok")
    assert tg._Q.get_nowait() == "rss &lt;= 85% &amp; ok"
    assert tg.send("<b>X</b>", html_ready=True) and tg._Q.get_nowait() == "<b>X</b>"


def test_strategy_stats_never_raises():
    assert main._tg_strategy_stats(None) == (None, None)
    assert main._tg_strategy_stats("no_such_tag_xyz") == (None, None)
