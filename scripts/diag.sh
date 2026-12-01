#!/bin/bash
# B-1785: one-call live check. usage: scripts/diag.sh <path> <outfile> [kotak] [keys...]
# Dispatches diag-curl.yml (ref main), waits, saves the job log, then prints only the named keys via diag_json.py.
set -e
P=$1; OUT=$2; shift 2
TOK=false; [[ "$1" == kotak ]] && { TOK=true; shift; }
R=repos/harshv0029/tv-paper-bot/actions
gh api -X POST $R/workflows/diag-curl.yml/dispatches -f ref=main -f "inputs[path]=$P" -f "inputs[with_kotak_token]=$TOK" >/dev/null
sleep 20
until S=$(gh api "$R/workflows/diag-curl.yml/runs?per_page=1" --jq '.workflow_runs[0] | "\(.id) \(.status) \(.conclusion)"') && [[ $S == *completed* ]]; do sleep 15; done
J=$(gh api "$R/runs/${S%% *}/jobs" --jq '.jobs[0].id')
gh api "$R/jobs/$J/logs" | sed -E 's/^[0-9T:.Z-]+ //' > "$OUT"
echo "run ${S}"
[[ $# -gt 0 ]] && python3 "$(dirname "$0")/diag_json.py" "$OUT" "$@" || true
