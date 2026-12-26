"""B-2105: the dry run pairs entries with exits from the order log, keeps the server's own rows, and cannot write."""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import rebuild_real_closed_trades as R  # noqa: E402

import main  # noqa: E402

T0 = 1797480000.0  # 17-Dec-2026 09:30 IST
TAG = "chan_kalman__band_mr__short__15m__atr4d0_hold40_ve10d0e4_z1d0_fl1515__v2"


def ev(i, sym, leg, event, new, detail="", prev=""):
    return {"id": i, "ts": T0 + i * 60, "symbol": sym + ".NS", "kotak_trading_symbol": sym + "-EQ", "leg": leg, "event": event,
            "prev_state": prev, "new_state": new, "detail": detail}


ENTRY = f"reason: paper short entry signal from strategy {TAG} passed the PFnet gate"


def test_pairs_prices_and_duplicates():
    e = [ev(1, "AAA", "short_entry", "confirmed", "short 9 @ Rs100.00", ENTRY),
         ev(5, "AAA", "sl", "filled", "filled @ Rs102.00", "x | trnsTp=B qty=4"),
         ev(6, "AAA", "short_cover", "confirmed", "no position", prev="short 5"),
         ev(7, "BBB", "entry", "confirmed", "long 2 @ Rs50.00", "reason: swing entry signal from strategy x__y passed the PFnet gate"),
         ev(8, "BBB", "exit", "confirmed", "closed, 2 @ Rs55.00", prev="long 2 @ Rs50.00"),
         ev(9, "CCC", "short_cover", "confirmed", "no position", prev="short 3"),
         ev(10, "DDD", "entry", "confirmed", "long 1 @ Rs10.00", ENTRY)]
    closed, orphans, still = R.pair(e + [dict(x, id=99) for x in e], "2026-12-17")
    a, b = closed
    assert a["exit_price"] is None and a["qty"] == 9 and a["strategy_tag"] == TAG  # 5 of 9 were bought back at an unlogged price
    assert b["exit_price"] == 55.0 and b["src_table"] == "real_positions_swing"
    assert [o["symbol"] for o in orphans] == ["CCC.NS"] and [s["symbol"] for s in still] == ["DDD.NS"]
    assert R.pair(e, "2026-12-18") == ([], [], [])


def test_page_row_wins_and_ledger_prices_the_rest():
    row = {"kotak_trading_symbol": "AAA-EQ", "direction": "short", "qty": 9, "exit_day": "2026-12-17", "entry_price": 100.0}
    out = R.combine([dict(row, qty=9.0, exit_price=101.0)], [dict(row, source="log"), dict(row, qty=1, source="log", exit_price=None)])
    assert [r["source"] for r in out] == ["page", "log"]
    R.add_ledger(out, [{"day": "2026-12-17", "trdsym": "AAA-EQ", "source": "kotak_positions", "buy_qty": 10, "buy_amt": 1008.0},  # 9 at the known 101
                       {"day": "2026-12-17", "trdsym": "AAA-EQ", "source": "opening", "buy_qty": 10, "buy_amt": 1.0}])
    assert out[0]["exit_price"] == 101.0 and out[1]["exit_price"] == 99.0


def test_two_exits_in_a_day_the_second_gets_what_is_left_of_the_fills():
    # SIEMENS short, 17-Dec-2026, Kotak's own fills: bought back at 4,019.80 (known) and 3,877.10
    row = {"exit_day": "2026-12-17", "kotak_trading_symbol": "SIEMENS-EQ", "direction": "short", "qty": 1, "source": "log"}
    rows = [dict(row, entry_price=3930.1, exit_price=4019.8), dict(row, entry_price=4045.0, exit_price=None)]
    R.add_ledger(rows, [{"day": "2026-12-17", "trdsym": "SIEMENS-EQ", "source": "kotak_positions", "buy_qty": 2.0, "buy_amt": 7896.9}])
    assert [r["exit_price"] for r in rows] == [4019.8, 3877.1]


def test_b1564_every_november_day_missing_from_the_ledger_is_in_the_note_file():
    import json
    note = json.load(open("docs/kotak_contract_note_fills.json"))
    assert {"2026-11-12", "2026-11-13"} <= set(note["covered_days"])
    tot = lambda d, s: round(sum(r[f"{s}_amt"] for r in note["rows"] if r["day"] == d), 2)  # noqa: E731
    assert (tot("2026-11-12", "buy"), tot("2026-11-12", "sell")) == (2479.5, 0.0)
    assert (tot("2026-11-13", "buy"), tot("2026-11-13", "sell")) == (2017.2, 1590.06)
    import roc_kpis
    closed, still_open, _ = roc_kpis.match_round_trips(note["rows"])  # three sales of 13-Nov had no record: they looked still held
    got = {t["symbol"]: t["gross_pnl_inr"] for t in closed if t["exit_day"] == "2026-11-13"}
    assert got == {"BDL-EQ": -13.95, "IOC-EQ": 7.76, "NMDC-EQ": -18.42}
    assert not {"BDL-EQ", "IOC-EQ", "NMDC-EQ"} & {o["symbol"] for o in still_open}


def test_effect_uses_the_bots_own_numbers_and_leaves_no_state():
    import strategy_registry as sr
    d = main._registry_entry(TAG)
    row = {"src_table": "real_positions_short", "direction": "short", "strategy_tag": TAG, "kotak_trading_symbol": "AAA-EQ", "qty": 1,
           "entry_price": 100.0, "exit_price": 98.0, "source": "log"}
    unpriced = dict(row, exit_price=None)
    eff = R.effect(main, [row, unpriced])
    assert row["net_ret_pct"] == pytest.approx(2.0 - sr.product_cost_pct(d.asset_class)) and unpriced["status"] == "unpriced"
    assert eff["before"] == {} and eff["after"][TAG]["real_n"] == 1 and sr.UPDATED_PFNET == {}


def test_no_write_path():
    src = open(R.__file__).read()
    assert "get_db" not in src and "DB_PATH" not in src and "requests" not in src
    assert set(re.findall(r'connect\((.*?)\)', src)) == {'":memory:"'}
