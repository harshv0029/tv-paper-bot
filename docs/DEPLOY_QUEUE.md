# Deploy queue (B-1842, user 2026-12-02: one production deploy a day, 08:30 IST)

The user's "deploy X" adds X under Pending. The 08:30 IST scheduled task deploys all Pending rows in one
deploy-gate run, verifies /health, then moves them to Deployed. Rules: CLAUDE.md + docs/CLAUDE_RULES_FULL.md (B-1842).

## Pending
| Item | Commit(s) | Approved (IST) | Real entry/exit? |
|---|---|---|---|
| B-2023 MCX all-variants wiring: 19 daily cells (10 + 9 new, replay run 49547464423) on GC/SI/CL/NG, real option legs via the View 1 gate | (this commit) | 2026-12-15 ~19:00 IST user "Once they qualify the pfnet then deploy" | Real entry: yes (more MCX cells; risk unchanged, 1% per trade) |

## Deployed
| Item | Commit(s) | Deploy run | Boot (IST) |
|---|---|---|---|
| B-2005 Upstash compression (viable stack + option candle chunks) | 5dad2d717 (main d74e8c793) | 49455031043 (user 'Deploy now' 15-Dec 08:56 IST; suite had 1 order-dependent failure, B-2015, fix later per user) | 2026-12-15 09:00:33 IST; upstash_ok true, rss 52.6%, unprotected [] at 09:04 IST |
| B-1971 /fno-tape MGET fill + journal previous session; B-1968 step 1 wait sampler | 21c3d54ce | 2026-12-14 10:33 IST user "Deploy" (market hours: right away) | run 49216573332 | 10:39:39 (live dc6f4cd423fd) |
| B-1942 + B-1943 View 6 restore + B-1945 Telegram skip cards + B-1946 viability history | e8148344d | 2026-12-09 ~11:10 IST user "Yes" to "deploy B-1942, B-1943, B-1945, B-1946" (market hours: right away) | run 48238413157 (2026-12-09 11:15 IST) | 11:19:49 (live b6a04aebff70) |
| B-1905 wiring (clean grid, run 47994981266) + B-1899 + B-1911 + B-1913 outage fix | 766876753 (deploy run 48008519233, 12:41 IST, outage: 80/80 workers stuck) | 2026-12-08 ~11:45 IST user "deploy B-1905 wiring + B-1899 after the clean results" (market hours: deploy as soon as the clean results are committed) | run 48219751457 (2026-12-09 08:47 IST, 08:30 queue) | 08:52:22 (live b1c0ce63073d) |
| B-1926 stage-4 PAPER permutations (Views 5/6/7) + View 6 duplicate-row cleanup | ec73027c8 | 2026-12-08 ~16:45 IST user "Yes" to "deploy B-1926" (08:30 IST queue) | run 48219751457 (2026-12-09 08:47 IST, 08:30 queue) | 08:52:22 (live b1c0ce63073d) |
| B-1935 Telegram fields + B-1937 open warm-up + B-1938 grey forced-qty card + B-1939 prev-day ATR + B-1940 paper archive merge | 78e6ebc61 | 2026-12-09 ~10:20 IST user "Deploy B-1935, B-1937, B-1938, B-1939 and B-1940" (market hours: right away) | run 48231702757 (2026-12-09 10:22 IST) | 10:26:40 (live 45671a6005d3) |
| B-1928 news clause attribution (multi-company headline) | 19ceca2cc | 2026-12-08 ~16:45 IST user "Yes" to the fix; shown to the user before deploy | run 48219751457 (2026-12-09 08:47 IST, 08:30 queue) | 08:52:22 (live b1c0ce63073d) |
| B-1930 Views 8/9 paper futures (+ option hedge) from View 1-viable equity paper trades | 0ca1b80ac | 2026-12-08 evening IST user "Deploy B-1930? Yes" (08:30 IST queue) | run 48219751457 (2026-12-09 08:47 IST, 08:30 queue) | 08:52:22 (live b1c0ce63073d) |
| B-1933 Telegram trade cards + :20 / 16:00 status (read-only notifications) | a1e11a49b e1ecb4bba | 2026-12-09 ~00:30 IST user "deploy B-1933" (08:30 IST queue) | run 48219751457 (2026-12-09 08:47 IST, 08:30 queue) | 08:52:22 (live b1c0ce63073d) |
| B-1914 (View 6 snapshot cache shadowed loop var; frozen Kotak spot) | 45c664018 | 2026-12-08 ~13:18 IST user "Yes" to deploy B-1914 (market hours: deploy now) | run 48013968110 (13:22 IST) | 13:23:25 (live c04e04bf6a7e) |
| B-1909 (multi-day ghost-delete guard) | 0e22fa4b8 | 2026-12-08 09:4x IST user "deploy B-1909" (market hours: deploy now) | run 47986221008 (2026-12-08 09:53 IST, market-hours deploy) | 09:56:49 (live 7d96d169c) |
| B-1897 (master switch ON: View 6 real leg 5m close trail + 8% catastrophe SL, limit-at-mid entry, 1 lot) | 20cfd1287 | 2026-12-08 09:4x IST user "deploy B-1897" (B-1899 replay not yet run) | run 47986221008 (2026-12-08 09:53 IST, market-hours deploy) | 09:56:49 (live 7d96d169c) |
| B-1879 (View 6 trail-only risk + real-skip visibility) | 432da3d00 | 47975542348 (2026-12-08 08:31 IST, by user "Run the production movement immediately") | 08:34:57 (live 28cd245e4) |
| B-1880 (View 6 trail seeded from the Kotak fill) | 25aa85827 | 47975542348 (2026-12-08 08:31 IST, by user "Run the production movement immediately") | 08:34:57 (live 28cd245e4) |
| B-1881 (gzip + curl --compressed) | 25aa85827 | 47975542348 (2026-12-08 08:31 IST, by user "Run the production movement immediately") | 08:34:57 (live 28cd245e4) |
| B-1882 (mock-drill news feeds) | 25aa85827 | 47975542348 (2026-12-08 08:31 IST, by user "Run the production movement immediately") | 08:34:57 (live 28cd245e4) |
| B-1885 (mock-session guard on off-day ticks) | 0781e6852 | 47975542348 (2026-12-08 08:31 IST, by user "Run the production movement immediately") | 08:34:57 (live 28cd245e4) |
| B-1884 (swing heal keeps the real tag; no instant sweep exit) | ea33b0880 | 47975542348 (2026-12-08 08:31 IST, by user "Run the production movement immediately") | 08:34:57 (live 28cd245e4) |
| B-1899 export endpoint (read-only research GET, no order code; rides along) | fd2f1a16d | 47975542348 (2026-12-08 08:31 IST, by user "Run the production movement immediately") | 08:34:57 (live 28cd245e4) |
| B-1896 A1 + A3 (books 7-12 long cells: 1d on the swing pass, 1h/4h on the 1h swing pass; View 1 viable cells place real orders with SL) | 2732c7841 77eb54fb5 | 47975542348 (2026-12-08 08:31 IST, by user "Run the production movement immediately") | 08:34:57 (live 28cd245e4) |
| B-1891 (View 6 + View 7 stage-3 PAPER grid; user 2026-12-07 "make them live for trade in view 5,6,7") | 02e9cabad | 2026-12-07 ~20:45 | No (paper only, parked _c3_) |
| B-1828 | 90830adb2 | 46871033264 | 2026-12-02 16:58:02 |
| B-1829 B-1830 B-1834 B-1838 | 46cd55f08 73343ec41 | 46877991054 | 2026-12-02 17:40:46 |
| B-1839 | 1c4d065de | 46881087221 | 2026-12-02 17:59:24 |
| B-1833 B-1835 B-1836 B-1840 (+B-1844 22d1e1db4, docs) | c67b102e7 22d1e1db4 | 47028897030 | 2026-12-03 09:09:24 (user "Deploy now" 08:56, 08:30 task lacked GitHub access) |
| B-1845 B-1846 B-1847 B-1848 (+B-1849/B-1850 docs) | d7bd8e144 c26c48f37 fdf241ab7 fe2314d76 | 47045253879 | 2026-12-03 11:21:32 (user 11:18 "deploy it now", B-1851 intraday rule) |
| B-1856 B-1852 (+B-1853..B-1855 docs) | 1d33f1602 f3718aaeb ed6fd4245 | 47051713279 | 2026-12-03 12:12:43 (user 12:09 "Deploy", B-1851 intraday rule) |
| B-1857 | 4282ab46e 31c66248f | 47059020820 | 2026-12-03 13:05 (user "Deploy 1857", B-1851 intraday rule) |
| B-1858 (+B-1857 again) | 405555483 | 47060266565 | 2026-12-03 13:16:14 boot (user "deploy B-1858", B-1851 intraday rule) |
| B-1859 B-1860 B-1862 B-1864 (B-1865 held out by revert d024e6177, re-applied ed481f14e) | 54b03fe38 47a33805f 742a9200d 9115e0833 | 47256950073 | 2026-12-04 08:42:05 (main 350262b07, 08:30 IST queue) |

| B-1866 B-1865 B-1711 (09:35 IST, user "deploy B-1866") + B-1867 (09:45 IST, user "Deploy 1867", market hours) | e31da33d7 3927abbd9 3f0e7e9f1 55541d1d0 7b8060f25 | 47264001848 + 47265234634 | 2026-12-04 09:48:36 (main 931432695, includes B-1867) |
| B-1868 B-1869 (user "Deploy both", market hours) | ef728d666 1b3f7609a | 47271727980 | 2026-12-04 10:42:19 IST boot (main a3fa0ffcd); verified 10:55 IST: View 6 last_scan live, by-index ok=true with Kotak day % |
| B-1923 B-1916 B-1917 B-1920 B-1922 (user "deploy ...", market hours) | 99866673a 0c1ad79ab | 48024434243 | 2026-12-08 14:31:41 IST boot (main 192726aec), upstash_ok true |
| B-1924 (user "deploy B-1924", market hours) | 406a34905 | 48030054483 | 2026-12-08 15:04:32 IST boot (main b50c3b21d), ancestor verified, upstash_ok true |
| B-1925 (user "Deploy B-1925 now", after close) | 371367f18 | 48040064200 | 2026-12-08 16:01 IST gate merge (main fa0194efa), 3be9401c6 ancestor verified |
| B-1951 B-1956 B-1950 B-1952 B-1953 B-1954 B-1955 (user "deploy all issues till now since morning in one go", market hours) | 963a2fb36 98c4d2852 | 48478108336 | 2026-12-10 10:50:38 IST boot (main bf59d74c4), ancestor verified; unprotected []; rss 65.3%; View 6 rule 2026-12-09 11:10 IST, git_restore.restored true (one earlier "database is locked" insert error was retried, as B-1956 intends) |
| B-1957 (user "deploy B-1957", market hours 11:53 IST) | 693a7dff4 b45295563 | 48486944234 | 2026-12-10 11:57:57 IST boot (main 60097aca1), ancestor verified; unprotected [] (3rd try; first two /real-protection-status calls timed out at 30 s just after boot); rss 70.0%; scheduler last_error null |
| B-1960 + B-1961 (user "deploy" after B-1961 done, market hours 13:43 IST) | 60b25a62f b9b37b3a5 | 48502520798 | 2026-12-10 13:47:33 IST boot (main a40e5d989), ancestor verified; unprotected []; rss 60.7%; scheduler last_error null |
| B-1964 + B-1965 + B-1966 (user "deploy all in one go once build including B-1964", market hours 14:52 IST) | 620650443 863db893d | 48513928057 | 2026-12-10 14:57:12 IST boot (main 2e060c340), 863db893d ancestor verified; unprotected []; rss 69.8%; upstash_ok true; scheduler last_error null (first tick after boot 306 s ago at 15:06 IST) |
| B-1970 (user "Deploy 1970", queued 19:25 IST 10-Dec) | f80dcdcfe | 48704898168 | 2026-12-11 08:53:47 IST boot (main cfc70c00c), ancestor verified; upstash_ok true on 3rd check (false right after boot, 09:00 IST wake); rss 55.7%; 4 holdings (qty 1-2) show unprotected before the 09:15 open, left to the open-protection path |
| 2026-12-14 11:59 IST | B-1973 (option-attempt reasons on /fo-entry-diagnosis, skipped_not_fo_stock) | Deployed: run 49227462842 success, boot 12:04:46 IST on 98140c429 (contains 3dfe4ed1c), RSS 64.5%, no unprotected positions, attempts_today live |
| 2026-12-14 12:34 IST | B-1968 (sweep pins 300 s, P&L and Upstash totals memo) | Deployed: run 49232144234 success, boot 12:39:11 IST on 2aae2f2ce (contains fdf0f0cbd), RSS 65.8%, no unprotected positions; 12:45 IST bar sweep complete 188/192 scanned in 178.4 s (was 58/199, ran_out_of_bar, ~280 s) |
| 2026-12-14 12:53 IST | B-1974 (attempts_today split: stock legs vs View 6 legs) | Deployed: run 49234725084 success, boot 12:57:53 IST on 568ad5196 (contains 201e02b60), RSS 64.4%; both lists live (attempts_today_v6 60 rows). Gap: the 53 index skipped_not_option_pool rows carry leg_key <CONTRACT>:SETUP (B-321 per-strike scan), not V6:, so they still land in the stock list (fix proposed) |
| 2026-12-14 13:13 IST | B-1902 + B-1898 + B-1739 (egress meter on /health, order-log dedupe, /entry-funnel?rejects=N) in 3f7f2e90a | DEPLOYED 13:40 IST on user 'Deploy all' together with 13eb8db42 (see next row) |
| 2026-12-14 13:36 IST | B-1975 + B-1976 + B-1977 + B-2002 + B-1974 :SETUP in 13eb8db42 (user 'Deploy all', market hours) | DEPLOYED: run 49241036705 success; boot_ist 13:40:33 IST; commit 8d73af74b (contains 13eb8db42 and 3f7f2e90a); rss_pct 60.5, memory ok; unprotected_positions [] |
| 2026-12-14 14:14 IST | Batch A+B (B-1978, B-1979, B-1980, B-1981, B-1982, B-1984, B-1986) in 1d807e070 (user 'Build n deploy batch a' + 'Deploy both in one go', market hours) | DEPLOYED: run 49247027535 success; boot_ist 14:18:29 IST; commit 2a5deac9eed6 (contains 1d807e070); rss_pct 62.4, memory ok; unprotected_positions [] (re-checked 14:25 IST) |
| 2026-12-15 16:33 IST | B-2012 (daily buy room = live Kotak Net, no double count) in c55b33c32 (user 'Deploy', after close) | QUEUED for the 16-Dec 08:30 IST deploy |
| 2026-12-15 17:10 IST | B-1985 (09:15 open-protect skips NSE holidays), B-1988 (single-flight F&O tick pass), B-1989 (order-log/F&O DB indexes) (user 'Yes build all and Deploy once built', after close) | QUEUED for the 16-Dec 08:30 IST deploy |
| 2026-12-15 17:15 IST | B-2020 (NSE holiday feed merged with the static list, MCX close 23:30/23:55 by US DST driving the commodity session and MCX cutoffs, purge window closed on NSE holidays, GET /exchange-calendar) + B-2021 (B-1735: reconcile alarm counts; off-hours NSE purge rows no longer fail the workflows, MCX always alarms) (user "Yes, commit and queue") | QUEUED for the 16-Dec 08:30 IST deploy; after deploy diag /exchange-calendar (source nse expected) |
| 2026-12-15 19:40 IST | 14 code-review fixes in 336625f62: B-1983 (partial stop top-up), B-1987 (shared login reads), B-1990, B-1991, B-1992, B-1993 (modify re-read), B-1994, B-1995, B-1996, B-1997, B-1998, B-1999 (15:30 order gate), B-2000, B-2001 (young-instance send hold) (user "Close all 27 pointers and deploy", after close) | QUEUED for the 16-Dec 08:30 IST deploy; real SL/order changes shown to the user 2026-12-15 |
