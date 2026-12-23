"""B-2061 / B-2062 / B-2165: every saved cell is in the registry under its own grammar tag, and none is wired."""
import re

import strategy_registry as sr
import strategy_registry_b2061 as b

import main

GRAMMAR = re.compile(r"^[a-z0-9_]+__[a-z0-9_]+__(long|short)__(1d|15m|5m)__[a-z0-9_]+__v\d+$")


def test_rows_registered_once_with_their_numbers():
    src = {*b.SR_SOURCE.values(), b.SHARE_SOURCE}
    rows = [s for s in sr.REGISTRY if s.source in src]
    assert len([s for s in rows if s.source in b.SR_SOURCE.values()]) == 2640 + 3168
    assert len([s for s in rows if s.source == b.SHARE_SOURCE]) == 3 * 4 * 17
    names = [s.name for s in sr.REGISTRY]
    assert all(names.count(s.name) == 1 for s in rows[::400]) and all(GRAMMAR.match(s.name) for s in rows)
    assert max(s.metrics.pfnet for s in rows if s.source in b.SR_SOURCE.values()) == 0.193
    assert not {s.name for s in rows} & set(main._STRATEGY_TAG_TO_REGISTRY_NAME.values())


def test_share_row_equals_the_full_sweep_table():
    import pandas as pd
    d = pd.read_csv("docs/backtest_data/b2165_share_sweep_20261222.csv.gz")
    assert len(d) == 23460
    g = d[(d.sig == "brk55") & (d.stop == "atr5.0") | (d.sig == "brk55") & (d.stop == "atr5")]
    best = g.loc[g[g.hold == 10].pf.idxmax()]
    row = next(s for s in sr.REGISTRY if s.name.startswith("fno_oi_brk__brk55dnoidn5_share__long__1d__atr5d0_") and "_h10__" in s.name)
    assert abs(row.metrics.pfnet - best.pf) < 2e-3 and row.metrics.n_trades == best.n
