# Deploy queue (B-1842, user 2026-12-02: one production deploy a day, 08:30 IST)

The user's "deploy X" adds X under Pending. The 08:30 IST scheduled task deploys all Pending rows in one
deploy-gate run, verifies /health, then moves them to Deployed. Rules: CLAUDE.md + docs/CLAUDE_RULES_FULL.md (B-1842).

## Pending
| Item | Commit(s) | Approved (IST) | Real entry/exit? |
|---|---|---|---|
| B-1866 (+B-1865, B-1711 ride along) | e31da33d7 3927abbd9 | 2026-12-04 09:18 (user "deploy B-1866", market hours -> runs 09:35 IST, outside 09:05-09:35) | No real entry/exit change: 38 paper-only View 6/7 tags (_cmb_ parked from real) |
| B-1865 (+B-1711) | 3f0e7e9f1 (re-applied ed481f14e) 55541d1d0 | 2026-12-04 09:01 (user "deploy B-1865", before the open -> next 08:30 IST, Mon 07-Dec) | No entry/exit/SL change; Upstash refused outside 09:00-15:45 IST incl. real-money mirrors (retry at open) |

## Deployed
| Item | Commit(s) | Deploy run | Boot (IST) |
|---|---|---|---|
| B-1828 | 90830adb2 | 46871033264 | 2026-12-02 16:58:02 |
| B-1829 B-1830 B-1834 B-1838 | 46cd55f08 73343ec41 | 46877991054 | 2026-12-02 17:40:46 |
| B-1839 | 1c4d065de | 46881087221 | 2026-12-02 17:59:24 |
| B-1833 B-1835 B-1836 B-1840 (+B-1844 22d1e1db4, docs) | c67b102e7 22d1e1db4 | 47028897030 | 2026-12-03 09:09:24 (user "Deploy now" 08:56, 08:30 task lacked GitHub access) |
| B-1845 B-1846 B-1847 B-1848 (+B-1849/B-1850 docs) | d7bd8e144 c26c48f37 fdf241ab7 fe2314d76 | 47045253879 | 2026-12-03 11:21:32 (user 11:18 "deploy it now", B-1851 intraday rule) |
| B-1856 B-1852 (+B-1853..B-1855 docs) | 1d33f1602 f3718aaeb ed6fd4245 | 47051713279 | 2026-12-03 12:12:43 (user 12:09 "Deploy", B-1851 intraday rule) |
| B-1857 | 4282ab46e 31c66248f | 47059020820 | 2026-12-03 13:05 (user "Deploy 1857", B-1851 intraday rule) |
| B-1858 (+B-1857 again) | 405555483 | 47060266565 | 2026-12-03 13:16:14 boot (user "deploy B-1858", B-1851 intraday rule) |
| B-1859 B-1860 B-1862 B-1864 (B-1865 held out by revert d024e6177, re-applied ed481f14e) | 54b03fe38 47a33805f 742a9200d 9115e0833 | 47256950073 | 2026-12-04 08:42:05 (main 350262b07, 08:30 IST queue) |
