import importlib.util
import os
import pathlib

R = pathlib.Path(__file__).resolve().parent.parent


def test_strategy_results_log_is_current():
    spec = importlib.util.spec_from_file_location("g", R / "scripts" / "gen_strategy_results_log.py")
    g = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(g)
    if os.environ.get("REGEN_RESULTS_DOCS") == "1":  # scripts/regen_results_docs.sh: write inside pytest (B-1903)
        (R / "docs" / "STRATEGY_RESULTS_LOG.md").write_text(g.render())
    assert (R / "docs" / "STRATEGY_RESULTS_LOG.md").read_text() == g.render(), \
        "stale: run python3 scripts/gen_strategy_results_log.py"


def test_pfnet_gt1_doc_is_current():
    spec = importlib.util.spec_from_file_location("g", R / "scripts" / "gen_strategy_results_log.py")
    g = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(g)
    if os.environ.get("REGEN_RESULTS_DOCS") == "1":
        (R / "docs" / "STRATEGY_PFNET_GT1.md").write_text(g.render_gt1())
    assert (R / "docs" / "STRATEGY_PFNET_GT1.md").read_text() == g.render_gt1()
