# Index option premium-proxy replay (B-1746 step 3), 2026-10-01 to 2026-11-26 IST

**PROXY_NOT_REAL_MONEY_EVIDENCE**: Black-Scholes proxy, IV = constant, 1 ATM lot, single leg, quick exit (<=15:10 IST).
Decision metric: PFnet after the 0.8% cost model, IS and OOS both > 1.00, >= 5 OOS trades.

Cells tested: 600. Pass both IS and OOS: **159**.

Top 25 by OOS PFnet(0.8%):

| Sym | TF | Dir | Trigger | Exit | Hold min | n | IS PF | OOS PF | OOS n | OOS avg % | INR/lot (proxy) | Pass |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ^BSESN | 5m | short | live_orb_trend_novol | s30_a15_t15 | 60 | 13 | 0.818 | 93.813 | 3 | 5.38 | 136.0 | no |
| ^NSEI | 15m | long | rsi_thrust | s15_a10_t10 | 375 | 12 | 1.132 | 19.509 | 4 | 17.05 | 10752.0 | no |
| ^NSEI | 15m | long | rsi_thrust | s20_a10_t10 | 375 | 12 | 0.919 | 19.509 | 4 | 17.05 | 8036.0 | no |
| ^NSEI | 5m | long | live_orb_trend_novol | s30_a15_t15 | 375 | 21 | 0.212 | 18.807 | 7 | 26.85 | 2700.0 | no |
| ^NSEI | 15m | long | rsi_thrust | s10_a5_t5 | 60 | 12 | 1.638 | 17.137 | 4 | 7.77 | 6471.0 | no |
| ^NSEI | 15m | long | live_orb_trend_novol | s10_a5_t5 | 30 | 19 | 1.164 | 16.659 | 7 | 9.27 | 4369.0 | yes |
| ^NSEI | 15m | long | live_orb_trend_novol | s15_a10_t10 | 30 | 19 | 1.161 | 16.659 | 7 | 9.27 | 4353.0 | yes |
| ^NSEI | 15m | long | live_orb_trend_novol | s20_a10_t10 | 30 | 19 | 1.182 | 16.659 | 7 | 9.27 | 4556.0 | yes |
| ^NSEI | 15m | long | live_orb_trend_novol | s30_a15_t15 | 30 | 19 | 1.273 | 16.659 | 7 | 9.27 | 5036.0 | yes |
| ^NSEI | 15m | long | live_orb_trend_novol | s15_a10_t10 | 375 | 19 | 1.841 | 13.912 | 7 | 28.4 | 18710.0 | yes |
| ^NSEI | 15m | long | live_orb_trend_novol | s20_a10_t10 | 375 | 19 | 1.672 | 13.912 | 7 | 28.4 | 17540.0 | yes |
| ^NSEI | 15m | long | ema_cross | s10_a5_t5 | 375 | 17 | 0.746 | 8.875 | 5 | 10.8 | 6568.0 | no |
| ^BSESN | 5m | long | live_orb_trend_novol | s15_a10_t10 | 60 | 20 | 1.367 | 7.534 | 7 | 22.0 | 7692.0 | yes |
| ^NSEI | 15m | long | atr_range_break | s10_a5_t5 | 30 | 28 | 2.024 | 7.253 | 11 | 9.47 | 13463.0 | yes |
| ^NSEI | 15m | long | atr_range_break | s15_a10_t10 | 30 | 28 | 2.103 | 7.253 | 11 | 9.47 | 13757.0 | yes |
| ^NSEI | 15m | long | atr_range_break | s20_a10_t10 | 30 | 28 | 2.103 | 7.253 | 11 | 9.47 | 13757.0 | yes |
| ^NSEI | 15m | long | atr_range_break | s30_a15_t15 | 30 | 28 | 2.103 | 7.253 | 11 | 9.47 | 13757.0 | yes |
| ^BSESN | 5m | long | live_orb_trend_novol | s15_a10_t10 | 375 | 20 | 1.246 | 7.159 | 7 | 22.54 | 6602.0 | yes |
| ^BSESN | 5m | long | live_orb_trend_novol | s30_a15_t15 | 375 | 20 | 0.389 | 7.098 | 7 | 33.61 | 15289.0 | no |
| ^BSESN | 15m | long | orb | s30_a15_t15 | 375 | 23 | 0.724 | 6.939 | 8 | 45.76 | 17004.0 | no |
| ^NSEI | 5m | long | live_orb_trend_novol | s15_a10_t10 | 375 | 21 | 0.286 | 6.916 | 7 | 19.82 | 5023.0 | no |
| ^NSEI | 15m | long | atr_range_break | s15_a10_t10 | 375 | 24 | 1.639 | 6.755 | 10 | 26.95 | 31767.0 | yes |
| ^NSEI | 15m | long | atr_range_break | s20_a10_t10 | 375 | 23 | 2.578 | 6.755 | 10 | 26.95 | 37593.0 | yes |
| ^NSEI | 15m | long | rsi_thrust | s15_a10_t10 | 60 | 12 | 1.02 | 6.658 | 4 | 2.73 | 1562.0 | no |
| ^NSEI | 15m | long | rsi_thrust | s20_a10_t10 | 60 | 12 | 0.862 | 6.658 | 4 | 2.73 | -475.0 | no |

Pooled over all 3 indices and both TFs (house wiring rule: pooled PFnet > 1.00), top 15 by OOS:

| Dir | Trigger | Exit | Hold min | IS n | IS PF | OOS n | OOS PF | Pass |
|---|---|---|---|---|---|---|---|---|
| long | live_orb_trend_novol | s30_a15_t15 | 375 | 50 | 0.89 | 28 | 5.04 | no |
| long | live_orb_trend_novol | s15_a10_t10 | 375 | 50 | 1.44 | 28 | 5.04 | yes |
| long | live_orb_trend_novol | s20_a10_t10 | 375 | 50 | 1.17 | 28 | 4.51 | yes |
| long | live_orb_trend_novol | s15_a10_t10 | 60 | 50 | 1.24 | 28 | 3.43 | yes |
| long | live_orb_trend_novol | s20_a10_t10 | 60 | 50 | 1.01 | 28 | 3.06 | yes |
| long | atr_range_break | s20_a10_t10 | 375 | 78 | 2.05 | 53 | 2.98 | yes |
| long | live_orb_trend_novol | s30_a15_t15 | 60 | 50 | 1.02 | 28 | 2.84 | yes |
| long | atr_range_break | s15_a10_t10 | 375 | 80 | 2.03 | 54 | 2.51 | yes |
| long | orb | s30_a15_t15 | 375 | 63 | 0.99 | 38 | 2.25 | no |
| long | orb | s3_a1_t1 | 375 | 63 | 1.66 | 38 | 2.17 | yes |
| long | orb | s3_a1_t1 | 60 | 63 | 1.66 | 38 | 2.16 | yes |
| long | atr_range_break | s30_a15_t15 | 375 | 70 | 2.17 | 49 | 2.16 | yes |
| long | atr_range_break | s20_a10_t10 | 30 | 95 | 1.73 | 65 | 2.16 | yes |
| long | atr_range_break | s30_a15_t15 | 30 | 95 | 1.59 | 65 | 2.05 | yes |
| long | atr_range_break | s20_a10_t10 | 60 | 85 | 2.06 | 58 | 2.05 | yes |

Pooled combos passing IS and OOS: **54** of 150. 600 single cells were tested, so single-cell passes include multiple-testing luck.
