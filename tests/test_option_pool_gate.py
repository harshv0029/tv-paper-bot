import main
import strategy_registry as sr


def test_pool_only_buy_or_options():
    seen = {"in": 0, "out": 0}
    for tag, name in main._STRATEGY_TAG_TO_REGISTRY_NAME.items():
        if tag in main._MCX_IP_REAL_CELLS or tag in main._IDX_IP_REAL_CELLS:  # B-2043: CE long / PE short by direction
            continue  # B-2023 (user 2026-12-17): MCX cells buy CE long / PE short by direction (test_b2023_mcx_intraday_paper)
        strat = next((x for x in sr.REGISTRY if x.name == name), None)
        if strat is None:
            assert main._option_pool_allows(tag) is False
            continue
        cats = {getattr(c, "value", c) for c in strat.categories}
        want = bool(cats & {"buy", "options"})
        assert main._option_pool_allows(tag) is want
        seen["in" if want else "out"] += 1
    assert seen["in"] >= 1 and seen["out"] >= 1


def test_unknown_or_empty_fails_closed():
    assert main._option_pool_allows(None) is False
    assert main._option_pool_allows("no_such_tag") is False


def test_b1799_view6_tag_is_in_the_pool():
    """B-1799: a View 6 tag maps to its own registry entry (registered OPTIONS)."""
    import main
    assert main._option_pool_allows(main.FNO_MOMO_VARIANTS[0]["tag"]) is True
