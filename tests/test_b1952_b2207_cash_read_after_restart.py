"""B-2207: a single-leg budget asked before the first cash read fetches the cash instead of refusing the signal.
(Name starts with test_b1952 so conftest leaves the real budget function in place.)"""
import main


def _budget(monkeypatch, tmp_path, refresh):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    monkeypatch.setattr(main, "_real_capital_cache", {"value": None, "fetched_at": 0.0, "error": None, "raw": None})
    monkeypatch.setattr(main, "_refresh_real_capital_cache", refresh)
    with main.closing(main.get_db()) as c:
        return main._single_leg_cash_budget(c)


def test_cash_not_read_yet_is_fetched(monkeypatch, tmp_path):
    assert _budget(monkeypatch, tmp_path, lambda: main._real_capital_cache.update(value=40000.0))[0] == 20000.0


def test_cash_that_cannot_be_read_still_refuses(monkeypatch, tmp_path):
    assert _budget(monkeypatch, tmp_path, lambda: None) == (None, "free Kotak cash unknown")
