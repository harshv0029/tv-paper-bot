"""B-1933 (user 2026-12-08): Telegram trade cards (viability-passed real attempts) + change re-sends + status text."""
import main
import telegram_notify as tg


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    sent = []
    monkeypatch.setattr(main._tgn, "send", lambda text, html_ready=False: sent.append(text) or True)
    return sent


def _attempt(c, ts, sym, status, strat="swing_tag_x", side="B", price=100.0, detail=None, day="2026-12-09"):
    c.execute("INSERT INTO real_trades (ts, day, symbol, side, qty, price_est, status, detail, strategy) "
              "VALUES (?,?,?,?,?,?,?,?,?)", (ts, day, sym, side, 1, price, status, detail, strat))
    c.commit()


def test_card_diff_and_text():
    a = tg.norm({"strategy": "s", "symbol": "X.NS", "entry": 10, "sl": 9, "sl_type": "Fixed", "executed": True})
    b = tg.norm({"strategy": "s", "symbol": "X.NS", "entry": 10, "sl": 9.5, "sl_type": "Fixed", "executed": True})
    ch = tg.diff(a, b)
    assert ch == [("sl", "Rs9.00", "Rs9.50")] and tg.sl_only(ch) and tg.diff(None, b) == []
    txt = tg.card_text({"strategy": "s", "symbol": "X.NS", "entry": 10, "sl": 9.5, "executed": True}, ch)
    assert "Changed: SL at Rs9.00 -&gt; Rs9.50" in txt and "Executed: YES" in txt and "Reason" not in txt
    assert "Executed: NO" in tg.card_text({"symbol": "Y", "executed": False, "reason": "skipped_no_cash"}, is_new=True)


def test_disabled_without_env_and_reads_render_names(monkeypatch):
    for n in tg.TOKEN_ENV + tg.CHAT_ENV:
        monkeypatch.delenv(n, raising=False)
    assert tg.enabled() is False and tg.send("x") is False
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN_omni0029", "dummy")
    assert tg.enabled() is False
    monkeypatch.setenv("TELEGRAM_CHAT_ID_omni0029", "1")
    assert tg.enabled() is True


def test_cards_viability_filter_skip_reason_sl_update_and_exit(tmp_path, monkeypatch):
    sent = _setup(tmp_path, monkeypatch)
    t0 = 1_800_000_000.0
    with main.closing(main.get_db()) as c:
        _attempt(c, t0, "AAA.NS", "skipped_strategy_not_viable")             # failed the gate: no card
        _attempt(c, t0 + 1, "BBB.NS", "skipped_insufficient_funds", detail="free cash Rs500 < Rs900")
        _attempt(c, t0 + 2, "CCC.NS", "confirmed", price=200.0)
        c.execute("INSERT INTO real_positions (symbol, kotak_trading_symbol, qty, entry_price, opened_at, day, "
                  "sl_order_id, sl_trigger_price, strategy) VALUES ('CCC.NS','CCC-EQ',1,201.5,?, '2026-12-09','o1',195.0,"
                  "'swing_tag_x')", (t0 + 2,))
        c.commit()
        assert main._tg_cards_pass(c, t0 + 10) == 2
        assert not any("AAA.NS" in s for s in sent)
        bbb = next(s for s in sent if "BBB.NS" in s)
        assert "Executed: NO" in bbb and "skipped_insufficient_funds" in bbb and "free cash" in bbb
        ccc = next(s for s in sent if "CCC.NS" in s)
        assert "Entry price: Rs201.50" in ccc and "SL at: Rs195.00" in ccc and "Executed: YES" in ccc
        assert main._tg_cards_pass(c, t0 + 70) == 0                         # nothing changed: nothing sent
        c.execute("UPDATE real_positions SET sl_trigger_price = 197.0")
        c.commit()
        assert main._tg_cards_pass(c, t0 + 130) == 0                        # SL-only change coalesces (5 min)
        assert main._tg_cards_pass(c, t0 + 400) == 1
        assert "Changed: SL at Rs195.00 -&gt; Rs197.00" in sent[-1]
        c.execute("DELETE FROM real_positions")
        _attempt(c, t0 + 500, "CCC.NS", "confirmed", price=210.0, detail=main.REAL_EXIT_ROW_MARK + " trail hit", side="S")
        assert main._tg_cards_pass(c, t0 + 560) == 1
        assert "TRADE CLOSED" in sent[-1] and "Exit price: Rs210.00" in sent[-1] and "Exit price -" in sent[-1]
        assert c.execute("SELECT closed FROM telegram_cards WHERE key LIKE '%CCC.NS%'").fetchone()[0] == 1


def test_mirrored_and_status_text_never_raises():
    assert "telegram_cards" in main._GENERIC_MIRROR_TABLES
    txt = main._tg_status_text(":20", main.ist_now())
    assert "Protection" in txt and "Trades today" in txt and "Render" in txt
