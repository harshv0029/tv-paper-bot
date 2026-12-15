"""B-2023 (user 2026-12-15): every MCX 1d exact-rule variant with PFnet > 1 is wired; replay-failed cells and ATR-only passes are not."""
import glob, json, os

D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs")


def _load():
    cells = json.load(open(os.path.join(D, "mcx_live_cells.json")))["cells"]
    r = json.load(open(os.path.join(D, "mcx_sweep_results.json")))
    return cells, r.get("results", r)


def test_every_pfnet_pass_exact_rule_is_wired_except_replay_failed():
    cells, res = _load()
    rep = {}
    for fn in glob.glob(os.path.join(D, "backtest_data", "mcx_live_replay_run_*.json")):
        for row in json.load(open(fn)).get("rows", []):
            rep[row["tag"]] = row["pfnet"]
    want = {t for t, m in res.items() if isinstance(m, dict) and len(t.split("__")) > 5 and t.split("__")[1] in ("gc", "si", "cl", "ng")
            and t.split("__")[3] == "1d" and t.split("__")[4] == "atrnone" and (m.get("pfnet") or 0) > 1 and not (t in rep and rep[t] < 1.0)}
    assert {c[0] for c in cells} == want
    assert len(want) >= 19


def test_no_atr_only_or_failed_cell_is_wired():
    cells, res = _load()
    for tag, sym, fam, params, pf in cells:
        assert "__atrnone__" in tag and pf > 1.0 and res[tag]["pfnet"] > 1.0
    assert "donchian_breakout__cl__long__1d__atrnone__v1" not in {c[0] for c in cells}  # replay PFnet 0.82


def test_main_loads_the_new_list():
    import main
    tags = {c[0] for c in main._load_mcx_daily_cells()}
    assert "supertrend__ng__short__1d__atrnone__v1" in tags and len(tags) >= 19
