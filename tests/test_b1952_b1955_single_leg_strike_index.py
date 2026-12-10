"""B-1952..B-1955 (user 2026-12-10): single-leg option buys pick the strike within ATM +-10 whose 1 lot fits the cash
budget (then the qty), may trade the expiry-day contract, the short's PE is sold when the short exits, and every index
with an option chain is scanned on its own daily candle (swing -> CE, short -> PE)."""
import datetime as dt
import os
import tempfile

import pytest

import main
import nse_fo_chain


def _rows(expiries, strikes, lot=75, otype="CE"):
    out = []
    for e in expiries:
        for k in strikes:
            out.append({"pOptionType": otype, "pExpiryDate": e.strftime("%d%b%Y"), "dStrikePrice;": k * 100.0,
                        "pSymbol": f"{e:%d}{k}{otype}", "pTrdSymbol": f"NIFTY{e:%d%b}{k}{otype}".upper(),
                        "lLotSize": lot})
    return out


@pytest.fixture
def chain(monkeypatch):
    today = dt.date.today()
    exps = [today, today + dt.timedelta(days=7)]
    state = {"prices": {}, "calls": [], "vol": {}, "oi": {}}

    def fo_rows(u, option_type=None):
        return _rows(exps, range(25000, 27001, 50), otype=option_type.upper()), None

    def quotes(lst, quote_type="ltp"):
        tok = lst[0]["instrument_token"]
        state["calls"].append(tok)
        k = int(tok[2:-2])
        px = state["prices"].get(k, max(1.0, 300 - abs(k - 26000) * 0.5))
        return [{"ltp": str(px), "last_volume": str(state["vol"].get(k, 10_000_000)),
                 "open_int": str(state["oi"].get(k, 10_000_000)),
                 "depth": {"buy": [{"price": str(px - 0.05)}], "sell": [{"price": str(px + 0.05)}]}}]

    monkeypatch.setattr(nse_fo_chain, "_fo_rows", fo_rows)
    monkeypatch.setattr(nse_fo_chain.kotak_neo, "quotes", quotes)
    state["today"], state["exps"] = today, exps
    return state


def test_budget_walks_otm_and_stays_within_10_strikes(chain):
    # ATM 26000 costs 300 x 75 = 22500; 26100 costs 250 x 75 = 18750 -> first fit under 19000
    c, err = nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "call", max_lot_cost=19000, min_dte=0)
    assert err is None and c["strike"] == 26100 and c["premium"] == 250.0
    p, err = nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "put", max_lot_cost=19000, min_dte=0)
    assert err is None and p["strike"] == 25900  # puts walk down
    c, err = nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "call", max_lot_cost=100, min_dte=0)
    assert c is None and err.startswith("no_liquid_strike_fits_budget") and len(chain["calls"]) == 3 + 3 + 11


def test_expiry_day_contract_allowed_only_when_asked(chain):
    c, _ = nse_fo_chain.select_nse_option_contract("NIFTY", 26000, "call", min_dte=0)
    assert c["dte"] == 0
    c, _ = nse_fo_chain.select_nse_option_contract("NIFTY", 26000, "call")
    assert c["dte"] == 7


def _db(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    return main.get_db()


def _pos(c, leg_key, tag, qty=75, px=100.0):
    c.execute("INSERT INTO real_fo_positions (leg_key, underlying, strategy_tag, kotak_trading_symbol, instrument_token,"
              " exchange_segment, qty, entry_price, opened_at, day) VALUES (?,?,?,?,?,?,?,?,?,?)",
              (leg_key, "X", tag, "XCE", "1", "nse_fo", qty, px, 0.0, "2026-12-10"))
    c.commit()


def test_cash_budget_is_half_of_free_cash_across_single_legs(monkeypatch):
    c = _db(monkeypatch)
    try:
        monkeypatch.setitem(main._real_capital_cache, "value", None)
        assert main._single_leg_cash_budget(c)[0] is None
        monkeypatch.setitem(main._real_capital_cache, "value", 40000.0)
        assert main._single_leg_cash_budget(c)[0] == 20000.0
        _pos(c, "A:PUT", "single_leg_short_put")  # 7500 used
        assert main._single_leg_cash_budget(c)[0] == round(0.5 * 47500 - 7500, 2)
    finally:
        c.close()


def test_short_exit_sells_only_its_own_pe(monkeypatch):
    c = _db(monkeypatch)
    try:
        closed = []
        monkeypatch.setattr(main, "_swing_option_underlying", lambda s: "TATAMOTORS")
        monkeypatch.setattr(main, "_close_real_fo_option_leg", lambda conn, row, why: closed.append((row["leg_key"], why)))
        _pos(c, "TATAMOTORS:PUT", "single_leg_v6:other")
        main._close_short_option_leg(c, "TATAMOTORS.NS", "paper short covered")
        assert closed == []
        c.execute("UPDATE real_fo_positions SET strategy_tag = 'single_leg_short_put'")
        c.commit()
        main._close_short_option_leg(c, "TATAMOTORS.NS", "paper short covered")
        assert closed and closed[0][0] == "TATAMOTORS:PUT" and "B-1954" in closed[0][1]
    finally:
        c.close()


def test_short_exits_call_the_pe_close():
    import inspect
    assert "_close_short_option_leg(conn, symbol, reason)" in inspect.getsource(main._maybe_place_real_short_exit)
    assert "_close_short_option_leg(conn, symbol, reason)" in inspect.getsource(main._maybe_place_real_swing_short_exit)


def test_index_scan_covers_every_option_chain_index(monkeypatch):
    import pandas as pd
    assert set(main._INDEX_OPTION_CHAIN_SYMBOLS.values()) == {
        "NIFTY", "BANKNIFTY", "SENSEX", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "BANKEX"}
    for y, u in main._INDEX_OPTION_CHAIN_SYMBOLS.items():
        assert main._REAL_OPTION_UNDERLYING[y] == u and u in nse_fo_chain._UNDERLYING_TO_SEGMENT
    df = pd.DataFrame({"Open": [1.0] * 60, "High": [1.0] * 60, "Low": [1.0] * 60, "Close": [100.0] * 60,
                       "Volume": [1] * 60})
    placed = []
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "_nse_closed_day", lambda t: False)
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 10, 10, 0))
    monkeypatch.setattr(main, "fetch_ohlc", lambda s, p, i: df)
    monkeypatch.setattr(main, "_is_strategy_viable_for_real_money", lambda t: t in ("primary_base", "gap_up_fade_short"))
    monkeypatch.setattr(main, "_fo_strike_setup_signals", lambda: (("power_play", lambda d: {"x": 1}),
                                                                  ("primary_base", lambda d: {"x": 1})))
    monkeypatch.setattr(main, "_index_option_short_signals", lambda: (("gap_up_fade_short", lambda d: {"x": 1}),))
    monkeypatch.setattr(main, "_maybe_place_real_fo_option_entry",
                        lambda conn, sym, spot, tag, right, **k: placed.append((sym, tag, right)))
    monkeypatch.setattr(main, "_index_option_scan_last_ts", 0.0)
    monkeypatch.setattr(main, "_index_option_entry_day", {})
    main._run_index_swing_option_scan(None)
    assert len(placed) == 14
    assert {(t, r) for _, t, r in placed} == {("primary_base", "call"), ("gap_up_fade_short", "put")}
    monkeypatch.setattr(main, "_index_option_scan_last_ts", 0.0)
    main._run_index_swing_option_scan(None)
    assert len(placed) == 14  # one entry per index and side per day


def test_equity_leg_and_index_mirror_pass_the_budget():
    import inspect
    for fn in (main._maybe_place_equity_option_leg, main._maybe_place_real_fo_option_entry):
        src = inspect.getsource(fn)
        assert "max_lot_cost=budget" in src and "budget_inr=budget" in src and "min_dte=" in src
        assert "lots_fn=_single_leg_lots_fn(conn, budget)" in src


def test_max_quantity_strike_wins_and_ties_stay_near_atm(chain):
    # 1 lot = 75 x premium; premium falls 25 per 50-strike step OTM from 300 at ATM 26000
    budget = 60000.0
    uncapped = lambda px, lot: int(budget // (px * lot))
    c, err = nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "call", max_lot_cost=budget, min_dte=0,
                                                     lots_fn=uncapped)
    assert err is None and c["strike"] == 26500  # 16 lots of the farthest strike in the +-10 band
    capped = lambda px, lot: min(int(budget // (px * lot)), 5)
    c, err = nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "call", max_lot_cost=budget, min_dte=0,
                                                     lots_fn=capped)
    assert err is None and c["strike"] == 26300  # first strike reaching the 5-lot cap, nearest ATM among the max


def test_lots_fn_respects_cash_risk_and_lot_cap(monkeypatch):
    monkeypatch.setattr(main, "_real_loss_budget", lambda conn: {"cap_inr": 1000.0, "real_pnl_today": -200.0})
    risk = max(main.FO_STRIKE_TRAIL_MAX_PCT, main.FO_OPTION_INITIAL_STOP_PCT) + main.FO_OPTION_SL_LIMIT_OFFSET_PCT
    fn = main._single_leg_lots_fn(None, 100000.0)
    cost = 10.0 * 75
    assert fn(10.0, 75) == min(int(100000 // cost), main.FO_MAX_LOTS_PER_ENTRY, int(800 // (cost * risk / 100)))
    monkeypatch.setattr(main, "_real_loss_budget", lambda conn: {"cap_inr": None, "real_pnl_today": None})
    assert main._single_leg_lots_fn(None, 1500.0)(10.0, 75) == 2


def test_b1957_illiquid_far_strikes_are_never_picked_for_quantity(chain):
    # TITAN 5300 CE case (user 2026-12-10): the cheap far-OTM strikes would give the most quantity but barely trade
    budget = 60000.0
    uncapped = lambda px, lot: int(budget // (px * lot))
    for k in range(26250, 26501, 50):
        chain["vol"][k] = 75 * 150  # under 200 lots today
    c, err = nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "call", max_lot_cost=budget, min_dte=0,
                                                     lots_fn=uncapped)
    assert err is None and c["strike"] == 26200  # most quantity among the liquid strikes only
    chain["vol"][26200] = 0.1 * 10_000_000  # < 20% of the busiest strike in the band
    c, err = nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "call", max_lot_cost=budget, min_dte=0,
                                                     lots_fn=uncapped)
    assert err is None and c["strike"] == 26100  # 26150 and 26100 both give 3 lots: the tie stays nearer ATM


def test_b1957_quantity_capped_at_5pct_of_volume_and_no_volume_fails_closed(chain):
    budget = 60000.0
    uncapped = lambda px, lot: int(budget // (px * lot))
    for k in range(25000, 27001, 50):
        chain["vol"][k] = 75 * 200  # every strike exactly 200 lots: 5% = 10 lots max
    c, err = nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "call", max_lot_cost=budget, min_dte=0,
                                                     lots_fn=uncapped)
    # 5% of 200 lots = 10 lots max: 26500 (premium 50, 16 lots by cash) and 26450 (75, 10 lots) both cap at 10;
    # the tie stays nearer ATM
    assert err is None and c["strike"] == 26450
    for k in range(25000, 27001, 50):
        chain["vol"][k] = 0
    c, err = nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "call", max_lot_cost=budget, min_dte=0,
                                                     lots_fn=uncapped)
    assert c is None and err.startswith("no_liquid_strike_fits_budget") and "no_volume" in err


def test_b1957_liquidity_screen_is_pure_and_fails_closed():
    f = lambda *a: nse_fo_chain.strike_liquid(*a, oi=75 * 600)
    assert nse_fo_chain.strike_liquid(75 * 300, 10, 10.1, 75, 0)[1] == "no_oi"
    assert nse_fo_chain.strike_liquid(75 * 300, 10, 10.1, 75, 0, oi=75 * 499)[1].startswith("oi499lots")
    assert f(None, 10, 10.1, 75, 0)[0] is False
    assert f(75 * 199, 10, 10.1, 75, 0)[1].startswith("vol199lots")
    assert f(75 * 300, 10, 10.1, 75, 75 * 3000)[1].endswith("ofbusiest")
    assert f(75 * 300, None, 10.1, 75, 0)[1] == "no_bid_ask"
    assert f(75 * 300, 10, 11, 75, 0)[1].startswith("spread")
    assert f(75 * 300, 10, 10.1, 75, 75 * 1000) == (True, "ok")


def test_b1957_open_interest_below_500_lots_is_skipped(chain):
    budget = 60000.0
    uncapped = lambda px, lot: int(budget // (px * lot))
    for k in range(26250, 26501, 50):
        chain["oi"][k] = 75 * 400
    c, err = nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "call", max_lot_cost=budget, min_dte=0,
                                                     lots_fn=uncapped)
    assert err is None and c["strike"] == 26200


def _watch(chain, clock, kw, per_min_lots, flat=()):
    """Run the selector once per 30 s for 7 minutes; per_min_lots(k) = lots traded per minute on strike k (0 = an
    empty minute); strikes in `flat` trade at an unchanged price."""
    vol = {k: 10_000_000.0 for k in range(25000, 27001, 50)}
    px0 = {k: max(1.0, 300 - abs(k - 26000) * 0.5) for k in vol}
    out = None
    for i in range(14):
        minute = int(clock["t"] // 60)
        for k in vol:
            if i % 2 == 0:  # once a minute
                vol[k] += 75 * per_min_lots(k, minute)
            chain["vol"][k] = vol[k]
            chain["prices"][k] = px0[k] if k in flat else px0[k] + (0.05 if minute % 2 else 0.0)
        out = nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "call", **kw)
        if out[0] is not None or out[1] != "awaiting_activity_look":
            return out, i
        clock["t"] += 30
    return out, 14


@pytest.fixture
def watch_env(chain, monkeypatch):
    import time as _t
    clock = {"t": 60_000_000.0}
    monkeypatch.setattr(_t, "time", lambda: clock["t"])
    monkeypatch.setattr(nse_fo_chain, "_minutes_since_open", lambda seg, now_ist=None: 60.0)
    budget = 60000.0
    kw = dict(max_lot_cost=budget, min_dte=0, lots_fn=lambda px, lot: int(budget // (px * lot)), activity_check=True)
    return chain, clock, kw


def test_b1959_waits_for_5_whole_minutes_then_buys_a_strike_trading_every_minute(watch_env):
    chain, clock, kw = watch_env
    (c, err), looks = _watch(chain, clock, kw, lambda k, m: 300 if k <= 26200 else 300)
    assert err is None and looks >= 10  # >= 5 whole minutes of looks before any decision
    assert "t5m" in c["liquidity_note"] and "lpm" in c["liquidity_note"]


def test_b1959_scattered_dots_strikes_are_skipped(watch_env):
    # far strikes trade only every other minute (2-3 of 5 minutes empty) -> skipped; nearer strikes trade every minute
    chain, clock, kw = watch_env
    (c, err), _ = _watch(chain, clock, kw, lambda k, m: 300 if k <= 26200 else (300 if m % 2 else 0))
    assert err is None and c["strike"] == 26200


def test_b1959_flat_price_strikes_are_skipped(watch_env):
    chain, clock, kw = watch_env
    flat = set(range(26250, 26501, 50))
    (c, err), _ = _watch(chain, clock, kw, lambda k, m: 300, flat=flat)
    assert err is None and c["strike"] == 26200


def test_b1959_activity_checks_are_pure():
    f = nse_fo_chain.strike_liquid
    base = dict(oi=75 * 600, check_activity=True, minutes_open=60)
    good = {"rate_per_min": 75 * 10, "traded": 5, "moved": 4, "minutes": 5}
    assert f(75 * 250, 10, 10.1, 75, 0, activity=good, **base)[1].startswith("pace4.2lpm")
    assert f(75 * 600, 10, 10.1, 75, 0, activity=None, **base)[1] == "no_activity_window"
    assert f(75 * 600, 10, 10.1, 75, 0, activity={**good, "traded": 3}, **base)[1].startswith("traded3of5min")
    assert f(75 * 600, 10, 10.1, 75, 0, activity={**good, "moved": 2}, **base)[1].startswith("moved2of5min")
    assert f(75 * 600, 10, 10.1, 75, 0, activity={**good, "rate_per_min": 75}, **base)[1].startswith("recent1.0lpm")
    assert f(75 * 600, 10, 10.1, 75, 0, activity=good, **base) == (True, "ok")
    assert f(75 * 250, 10, 10.1, 75, 0, oi=75 * 600) == (True, "ok")  # paper/display callers: activity checks off


def test_b1959_watch_requeues_each_tick_then_gives_up(monkeypatch):
    import time as _t
    clock = {"t": 1000.0}
    monkeypatch.setattr(_t, "time", lambda: clock["t"])
    calls, logs = [], []
    monkeypatch.setattr(main, "_log_real_fo_attempt", lambda c, lk, side, st, **k: logs.append(st))

    def fake_leg(c, *a, **k):
        calls.append(a)
        main._option_activity_retry(c, "TITAN:CALL", "awaiting_activity_look", "_maybe_place_equity_option_leg", a, {})
    monkeypatch.setattr(main, "_maybe_place_equity_option_leg", fake_leg)
    assert main._option_activity_retry(None, "TITAN:CALL", "no_liquid_strike_fits_budget:1", "x", (), {}) is False
    assert main._option_activity_retry(None, "TITAN:CALL", "awaiting_activity_look", "_maybe_place_equity_option_leg",
                                       ("TITAN.NS", "tag", "call"), {}) is True
    assert logs == ["pending_activity_check"]
    main._run_option_activity_retries(None)
    assert calls == []  # not due yet
    for _ in range(30):
        clock["t"] += 30
        main._run_option_activity_retries(None)
    assert len(calls) == main.OPTION_ACTIVITY_MAX_S // 30 + 1 and main._option_activity_retries == {}
    assert logs == ["pending_activity_check"]  # one pending row; the final call logs its own outcome


def test_b1959_both_real_entry_paths_use_the_activity_check():
    import inspect
    for fn in (main._maybe_place_equity_option_leg, main._maybe_place_real_fo_option_entry):
        src = inspect.getsource(fn)
        assert "activity_check=True" in src and "_option_activity_retry(" in src
