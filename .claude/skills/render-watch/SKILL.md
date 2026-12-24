---
name: render-watch
description: Intraday Render watchdog (B-1627). Hourly market-hours check of the live bot (health, memory, restarts, protection, scheduler) with in-rule mitigation. Use when the scheduled intraday watchdog fires or the user says "check render".
---

# render-watch (B-1627)

Read CLAUDE.md first; every rule applies. Real-money bot. Keep each run short (token discipline): one diag-curl per
endpoint, parse only the needed keys, no long output. Skip entirely if today is not an NSE trading day.

## 1. Check (diag-curl.yml, ref main, input `path`; scratchpad diagwait.sh saves the log)
1. `/real-protection-status`: any unprotected real position is the top priority.
2. `/health`: boot_ist, uptime_min, rss_pct, memory_level, stage_rss (largest deltas), watchdog_alarms_today,
   mirror_auth_alarm, upstash_ok, loop_lag_s.
3. `/restart-history`: restarts today, in market hours, cause_guess, prev_peak_rss_mb (sort events by boot_ts).
4. `/scheduler-status`: last_error, tick age (tick older than 10 min = stalled).
5. Last 2 h of GitHub Actions: failed deploy-gate, kotak-reconcile, journal-sync runs.

6. Missed trades (user 2026-12-24, every hourly run): `/entry-funnel?rejects=1` plus `/index-intraday-paper` and `/mcx-intraday-paper?limit=500`,
   then `coverage.py` from the daily-review skill (same three file names; its TODAY and ORDER ATTEMPTS lines are enough). Ask: did an allowed
   strategy signal and not get a real order, and why? Is a paper-only holding blocking it? Did an engine open paper trades with no real
   one? Did attempts by allowed strategies fall against earlier days? Is an engine scanning nothing, or are saves refused
   (`/upstash-usage` paused_for_day)? The bot being healthy does not answer these.

## 2. Classify
- RED: unprotected position; scheduler stalled; restart in the last hour in market hours; rss_pct >= 85;
  mirror/Upstash auth alarm; reconcile failing.
- AMBER: rss_pct 70-85 and rising; repeated watchdog alarms; loop_lag_s > 30; a failed Actions run.
- AMBER too: an allowed strategy lost a real entry for a cause that is not a money, risk or viability rule, or a check in step 6 has no answer.
- GREEN: none of the above. Then reply in 1-2 lines plus the footer and stop.

## 3. Mitigate (inside the rules only)
- Unprotected position: dispatch the existing reconcile / auto-heal path now (allowed without waiting).
- Restart or memory: find the stage with the big stage_rss delta, root-cause it in code, build the fix with a test,
  run the full suite, ast.parse, commit and push to claude/confident-fermi-mlqbka.
- Any other bug: same as above. Diagnostic and reconcile workflows may be dispatched (1 running + 1 queued).
- Outage auto-deploy (user grant 2026-11-18 13:15 IST, "Outage fixes only"): when Render is in an OUTAGE (crash /
  OOM restart loop: 2+ market-hours restarts today; or scheduler stalled > 10 min) and the fix touches ONLY memory,
  crash, startup or scheduler-liveness code, you may run deploy-gate.yml (ref main, source_ref the working branch)
  without waiting, after the full suite is green and ast.parse passes. Never between 09:05 and 09:35 IST (open
  protection). Report each such deploy to the user right after, with the evidence, and verify /health shows the new
  commit. A fix that touches any entry, sizing, exit, SL, order or kill-switch code does NOT qualify.
- NOT allowed without the user's explicit word: any other Deploy Gate / merge to main, any rule that decides real entries,
  sizing or exits, a new kill switch, tuning off one result. Build, push, and list under "Input required" with
  the evidence and the expected impact, so the user can say "deploy X".

- Usage limits (B-1902): `/health render_egress` level AMBER (month pace over 25 GB) or RED (over it) and `/upstash-usage`
  `month_used_bytes` over `month_allowed_to_date_bytes` = AMBER, over `month_limit_bytes` = RED; name the top paths / families.

## 4. Record
- One backlog row per new finding (never fold); learnings entry when there is a lesson.
- Re-check later by arming send_later when a fix or heal is in flight.
- Telegram (B-1933): dispatch telegram-notify.yml (ref main, `inputs[text]`) with "Watchdog HH:20 IST: GREEN/AMBER/RED" plus
  one line per finding and what was done (no account ids, no order ids). The app already sends its own :20 status.
- Reply: status (GREEN/AMBER/RED), what was found, what was done, IST times, then the 6-item footer.
