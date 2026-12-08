#!/usr/bin/env bash
# B-1903: regenerate STRATEGY_RESULTS_LOG.md + STRATEGY_PFNET_GT1.md inside pytest (the rule), one line of output.
cd "$(dirname "$0")/.." && REGEN_RESULTS_DOCS=1 python3 -m pytest -q tests/test_strategy_results_log_fresh.py 2>&1 | tail -1
