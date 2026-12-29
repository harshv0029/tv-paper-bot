"""B-2209 (user 2026-12-24): checks before a real option buy. 1) commodity legs use the 5-minute activity watch, 2) the option
must have moved by its own cost, 3) the strike near the price first. Every money and risk cap is unchanged."""
import time

import pytest

import main
import nse_fo_chain as nfc
from tests.test_b1952_b1955_single_leg_strike_index import _watch_minutes, act_env, chain  # noqa: F401 (fixtures)

LEG = "NATGASMINI:CALL"
CON = {"instrument_token": "77", "premium": 13.95, "lot_size": 250, "exchange_segment": "mcx_fo", "kotak_trading_symbol": "NATGASMINI21JAN27330CE"}


@pytest.fixture
def looks(monkeypatch):
    monkeypatch.setattr(nfc, "_VOL_SAMPLES", {})

    def put(prices, step=60, trade=True):
        now = time.time()
        for i, p in enumerate(prices):
            nfc._VOL_SAMPLES.setdefault("77", []).append((now - step * (len(prices) - 1 - i), 1000 + (i * 10 if trade else 0), p, 0.4, 1))
    return put


# ---- check 1
def test_commodity_buy_waits_for_the_watch_instead_of_the_20s_look(act_env, monkeypatch):  # noqa: F811
    _chain, clock, kw = act_env
    monkeypatch.setattr(nfc, "_sleep", lambda s: pytest.fail("a 20 s look was taken"))
    assert nfc.select_nse_option_contract("NIFTY", 26010, "call", activity_check="watch", **kw) == (None, nfc.NO_WATCH_YET)
    _watch_minutes(_chain, clock, lambda k, m: 300)
    c, err = nfc.select_nse_option_contract("NIFTY", 26010, "call", activity_check="watch", **kw)
    assert err is None and "hi" in c["liquidity_note"]


@pytest.fixture
def waiting(monkeypatch):
    logs, buys = [], []
    monkeypatch.setattr(main, "_MCX_OPT_WAIT", {})
    monkeypatch.setattr(main, "_log_real_fo_attempt", lambda c, k, s, ev, **kw: logs.append(ev))
    monkeypatch.setattr(main, "_switch_allows_entries", lambda c: True)
    monkeypatch.setattr(main, "_mcx_inr_spot", lambda u: 318.3)
    monkeypatch.setattr(main, "_maybe_place_real_fo_option_entry", lambda c, s, sp, t, r, tag_col=None: buys.append((s, sp, t, r, tag_col)))
    return logs, buys


class _Conn:
    def __init__(self, open_):
        self.open_ = open_

    def execute(self, *a):
        return self

    def fetchone(self):
        return (1,) if self.open_ else None


def test_waiting_signal_is_asked_again_and_logged_once(waiting):
    logs, buys = waiting
    col = main.MCX_IP_REAL_PREFIX + "t"
    for _ in range(2):
        main._mcx_opt_wait_add(None, LEG, "NG=F", "t", "call", col)
    assert logs == ["skipped_waiting_for_activity_watch"]
    assert main._mcx_opt_wait_retry(_Conn(True)) == 1 and buys == [("NG=F", 318.3, "t", "call", col)] and not main._MCX_OPT_WAIT


def test_a_longer_wait_keeps_its_first_time_then_ends(waiting, monkeypatch):
    logs, _ = waiting
    col = main.MCX_IP_REAL_PREFIX + "t"
    main._mcx_opt_wait_add(None, LEG, "NG=F", "t", "call", col)
    main._MCX_OPT_WAIT[(LEG, col)]["ts"] = t0 = time.time() - 600
    monkeypatch.setattr(main, "_maybe_place_real_fo_option_entry",
                        lambda c, s, sp, t, r, tag_col=None: main._mcx_opt_wait_add(c, LEG, s, t, r, tag_col))
    main._mcx_opt_wait_retry(_Conn(True))
    assert main._MCX_OPT_WAIT[(LEG, col)]["ts"] == t0
    main._MCX_OPT_WAIT[(LEG, col)]["ts"] = time.time() - main.MCX_OPT_WAIT_MAX_S - 1
    assert main._mcx_opt_wait_retry(_Conn(True)) == 0 and not main._MCX_OPT_WAIT
    assert logs[-1] == "skipped_activity_watch_wait_over"


@pytest.mark.parametrize("open_,switch", [(False, True), (True, False)])
def test_no_buy_after_the_paper_trade_closed_or_the_switch_went_off(waiting, monkeypatch, open_, switch):
    logs, buys = waiting
    monkeypatch.setattr(main, "_switch_allows_entries", lambda c: switch)
    main._mcx_opt_wait_add(None, LEG, "NG=F", "t", "call", main.MCX_IP_REAL_PREFIX + "t")
    main._mcx_opt_wait_retry(_Conn(open_))
    assert buys == [] and logs[-1] == "skipped_activity_watch_wait_over"


# ---- check 2
def test_an_option_that_did_not_move_by_its_cost_is_refused(looks):
    looks([13.95, 13.95, 14.0, 13.95, 14.0, 13.95])
    ok, note = main._option_move_check(None, CON, 750, 0.05)
    assert not ok and "move 0.05 against cost 0.15" in note
    assert main._option_move_check(None, dict(CON, exchange_segment="nse_fo"), 750, 0.05) == (True, note)  # logged, not refused


def test_an_option_that_moved_enough_passes(looks):
    looks([13.95, 14.0, 14.2, 14.3, 14.25, 14.4])
    assert main._option_move_check(None, CON, 750, 0.05)[0]


def test_old_prices_without_trades_are_not_a_move(looks):
    looks([13.0, 14.0, 13.0, 14.0, 13.0, 14.0], trade=False)
    assert nfc.recent_move("77") == 0.0


def test_unread_move_is_allowed_and_said(looks):
    class C:
        def execute(self, *a):
            raise RuntimeError("no table")
    assert main._option_move_check(C(), CON, 750, 0.05) == (True, "10-min move unread")


# ---- check 3
def test_near_miss_is_pure():
    f = lambda s, p, d: {1: 0.52, 2: -0.43, 3: 0.9}[s]  # noqa: E731
    assert [nfc.near_miss((0.45, 0.60, f), s, 1, 1) for s in (1, 2, 3, 4)] == [0.0, 0.02, 0.3, 1.0]


def test_delta_of_todays_gas_strikes():
    lo, hi, fn = main._near_strike(318.3, "call", "commodity")
    assert (lo, hi) == (0.45, 0.60)
    assert abs(fn(330, 13.95, 28) - 0.43) < 0.02 and abs(fn(320, 18.1, 28) - 0.52) < 0.02
    assert main._near_strike(318.3, "call", "view6") is None and main._near_strike(26000, "put", "stock")


def test_strike_near_the_price_goes_before_more_lots(act_env):  # noqa: F811
    _chain, clock, kw = act_env
    _watch_minutes(_chain, clock, lambda k, m: 300)
    near = (0.45, 0.60, lambda s, p, d: 0.52 - (s - 26000) / 2000.0)  # 26000 0.52, 26100 0.47, 26150 0.445
    c, err = nfc.select_nse_option_contract("NIFTY", 26010, "call", activity_check="history", near=near, **kw)
    assert err is None and c["strike"] in (26000, 26050, 26100)
    far, _ = nfc.select_nse_option_contract("NIFTY", 26010, "call", activity_check="history", **kw)
    assert far["strike"] > c["strike"]  # without the rule the cheaper, farther strike wins on lots
