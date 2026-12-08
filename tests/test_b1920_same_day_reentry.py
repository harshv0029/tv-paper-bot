"""B-1920 (user 2026-12-08): same-day re-entry allowed in every category; the cooldown sits behind one flag."""
import main


def test_flag_on_and_every_cooldown_site_gated():
    src = open(main.__file__).read()
    assert main.ALLOW_SAME_DAY_REENTRY is True
    assert src.count("if not ALLOW_SAME_DAY_REENTRY and _kotak_") == 4
    assert "    if _kotak_sold_today(kotak_symbol):" not in src and "    if _kotak_bought_today(kotak_symbol):" not in src
