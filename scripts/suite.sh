#!/bin/bash
# B-1785: full suite + ast.parse, prints only the last 3 lines. usage: scripts/suite.sh [logfile]
LOG=${1:-/tmp/suite.log}
python3 -c "import ast;ast.parse(open('main.py').read())" || { echo "ast.parse FAILED"; exit 1; }
python3 -m pytest -q -n auto -p no:cacheprovider > "$LOG" 2>&1; RC=$?
grep -E "^FAILED" "$LOG" | head -10; tail -1 "$LOG"; exit $RC
