# Deploy queue (B-1842, user 2026-12-02: one production deploy a day, 08:30 IST)

The user's "deploy X" adds X under Pending. The 08:30 IST scheduled task deploys all Pending rows in one
deploy-gate run, verifies /health, then moves them to Deployed. Rules: CLAUDE.md + docs/CLAUDE_RULES_FULL.md (B-1842).

## Pending
| Item | Commit(s) | Approved (IST) | Real entry/exit? |
|---|---|---|---|
| B-1845 (day-open capital: Upstash read once per day on a miss, metered) | d7bd8e144 | 2026-12-03 user "Deploy both" | No (read cache only; loss-cap basis unchanged) |
| B-1846 (View 6 pages fast: cached per-variant totals; SQLite WAL) | c26c48f37 | 2026-12-03 user "Deploy both" | No (same viability numbers; WAL changes no rule) |

## Deployed
| Item | Commit(s) | Deploy run | Boot (IST) |
|---|---|---|---|
| B-1828 | 90830adb2 | 46871033264 | 2026-12-02 16:58:02 |
| B-1829 B-1830 B-1834 B-1838 | 46cd55f08 73343ec41 | 46877991054 | 2026-12-02 17:40:46 |
| B-1839 | 1c4d065de | 46881087221 | 2026-12-02 17:59:24 |
| B-1833 B-1835 B-1836 B-1840 (+B-1844 22d1e1db4, docs) | c67b102e7 22d1e1db4 | 47028897030 | 2026-12-03 09:09:24 (user "Deploy now" 08:56, 08:30 task lacked GitHub access) |
