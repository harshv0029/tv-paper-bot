"""B-2237: the 48 flag rules at 4h / 1h / 15m / 5m are registered once, with their own numbers, and wired nowhere."""
import json

import main
import strategy_registry as sr
import strategy_registry_b2237 as b


def test_flag_rows_registered_once_and_not_wired():
    want = {r["tag"]: r for run in json.load(open(b.FILE))["runs"].values() for r in run["rows"]}
    rows = [s for s in sr.REGISTRY if s.source == b.SOURCE]
    names = [s.name for s in sr.REGISTRY]
    assert len(rows) == 48 and len(set(names)) == len(names)
    assert {s.timeframe for s in rows} == {"4h", "1h", "15m", "5m"}
    for s in rows:
        r = want[s.name]
        assert (s.metrics.pfnet, s.metrics.n_trades) == (r["pfnet"], r["n"]) and s.metrics.pfnet < 1
        assert s.entry_fn is None and s.status == sr.StrategyStatus.RESEARCH and not s.is_viable()
        assert ("short" in s.name.split("__")) == (s.categories == (sr.TradeCategory.SHORT_SELL,))
    assert not {s.name for s in rows} & set(main._STRATEGY_TAG_TO_REGISTRY_NAME.values())
