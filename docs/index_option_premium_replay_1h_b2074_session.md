# Index option premium-proxy replay (B-1746 step 3), 2024-12-01 to 2026-11-26 IST

**PROXY_NOT_REAL_MONEY_EVIDENCE**: Black-Scholes proxy, IV = constant, 1 ATM lot, single leg, quick exit (<=15:10 IST).
Decision metric: PFnet after the 0.8% cost model, IS and OOS both > 1.00, >= 5 OOS trades.

Cells tested: 300. Pass both IS and OOS: **35**.

Top 25 by OOS PFnet(0.8%):

| Sym | TF | Dir | Trigger | Exit | Hold min | n | IS PF | OOS PF | OOS n | OOS avg % | INR/lot (proxy) | Pass |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ^NSEI | 1h | long | rsi_thrust | s3_a1_t1 | 30 | 40 | 0.433 | 5.54 | 14 | 10.32 | 3201.0 | no |
| ^NSEI | 1h | long | rsi_thrust | s3_a1_t1 | 60 | 40 | 0.433 | 5.54 | 14 | 10.32 | 3201.0 | no |
| ^NSEI | 1h | long | rsi_thrust | s10_a5_t5 | 30 | 40 | 0.433 | 5.54 | 14 | 10.32 | 3201.0 | no |
| ^NSEI | 1h | long | rsi_thrust | s10_a5_t5 | 60 | 40 | 0.433 | 5.54 | 14 | 10.32 | 3201.0 | no |
| ^NSEI | 1h | long | rsi_thrust | s15_a10_t10 | 30 | 40 | 0.433 | 5.54 | 14 | 10.32 | 3201.0 | no |
| ^NSEI | 1h | long | rsi_thrust | s15_a10_t10 | 60 | 40 | 0.433 | 5.54 | 14 | 10.32 | 3201.0 | no |
| ^NSEI | 1h | long | rsi_thrust | s20_a10_t10 | 30 | 40 | 0.433 | 5.54 | 14 | 10.32 | 3201.0 | no |
| ^NSEI | 1h | long | rsi_thrust | s20_a10_t10 | 60 | 40 | 0.433 | 5.54 | 14 | 10.32 | 3201.0 | no |
| ^NSEI | 1h | long | rsi_thrust | s30_a15_t15 | 30 | 40 | 0.433 | 5.54 | 14 | 10.32 | 3201.0 | no |
| ^NSEI | 1h | long | rsi_thrust | s30_a15_t15 | 60 | 40 | 0.433 | 5.54 | 14 | 10.32 | 3201.0 | no |
| ^BSESN | 1h | long | rsi_thrust | s3_a1_t1 | 30 | 39 | 0.165 | 3.114 | 16 | 14.46 | 197.0 | no |
| ^BSESN | 1h | long | rsi_thrust | s3_a1_t1 | 60 | 39 | 0.165 | 3.114 | 16 | 14.46 | 197.0 | no |
| ^BSESN | 1h | long | rsi_thrust | s10_a5_t5 | 30 | 39 | 0.165 | 3.114 | 16 | 14.46 | 197.0 | no |
| ^BSESN | 1h | long | rsi_thrust | s10_a5_t5 | 60 | 39 | 0.165 | 3.114 | 16 | 14.46 | 197.0 | no |
| ^BSESN | 1h | long | rsi_thrust | s15_a10_t10 | 30 | 39 | 0.165 | 3.114 | 16 | 14.46 | 197.0 | no |
| ^BSESN | 1h | long | rsi_thrust | s15_a10_t10 | 60 | 39 | 0.165 | 3.114 | 16 | 14.46 | 197.0 | no |
| ^BSESN | 1h | long | rsi_thrust | s20_a10_t10 | 30 | 39 | 0.165 | 3.114 | 16 | 14.46 | 197.0 | no |
| ^BSESN | 1h | long | rsi_thrust | s20_a10_t10 | 60 | 39 | 0.165 | 3.114 | 16 | 14.46 | 197.0 | no |
| ^BSESN | 1h | long | rsi_thrust | s30_a15_t15 | 30 | 39 | 0.165 | 3.114 | 16 | 14.46 | 197.0 | no |
| ^BSESN | 1h | long | rsi_thrust | s30_a15_t15 | 60 | 39 | 0.165 | 3.114 | 16 | 14.46 | 197.0 | no |
| ^BSESN | 1h | short | rsi_thrust | s30_a15_t15 | 375 | 42 | 0.65 | 2.357 | 16 | 19.41 | 3881.0 | no |
| ^NSEI | 1h | short | rsi_thrust | s20_a10_t10 | 375 | 45 | 0.58 | 2.109 | 18 | 14.82 | 3036.0 | no |
| ^NSEI | 1h | short | rsi_thrust | s30_a15_t15 | 375 | 44 | 0.606 | 1.968 | 18 | 14.03 | 2165.0 | no |
| ^BSESN | 1h | short | ema_cross | s15_a10_t10 | 375 | 57 | 0.552 | 1.956 | 25 | 17.54 | -5599.0 | no |
| ^NSEI | 1h | short | ema_cross | s20_a10_t10 | 375 | 57 | 1.224 | 1.945 | 25 | 12.49 | 18905.0 | yes |

Pooled over all 3 indices and both TFs (house wiring rule: pooled PFnet > 1.00), top 15 by OOS:

| Dir | Trigger | Exit | Hold min | IS n | IS PF | OOS n | OOS PF | Pass |
|---|---|---|---|---|---|---|---|---|
| long | rsi_thrust | s3_a1_t1 | 30 | 49 | 0.29 | 30 | 3.66 | no |
| long | rsi_thrust | s3_a1_t1 | 60 | 49 | 0.29 | 30 | 3.66 | no |
| long | rsi_thrust | s10_a5_t5 | 30 | 49 | 0.29 | 30 | 3.66 | no |
| long | rsi_thrust | s10_a5_t5 | 60 | 49 | 0.29 | 30 | 3.66 | no |
| long | rsi_thrust | s15_a10_t10 | 30 | 49 | 0.29 | 30 | 3.66 | no |
| long | rsi_thrust | s15_a10_t10 | 60 | 49 | 0.29 | 30 | 3.66 | no |
| long | rsi_thrust | s20_a10_t10 | 30 | 49 | 0.29 | 30 | 3.66 | no |
| long | rsi_thrust | s20_a10_t10 | 60 | 49 | 0.29 | 30 | 3.66 | no |
| long | rsi_thrust | s30_a15_t15 | 30 | 49 | 0.29 | 30 | 3.66 | no |
| long | rsi_thrust | s30_a15_t15 | 60 | 49 | 0.29 | 30 | 3.66 | no |
| short | rsi_thrust | s30_a15_t15 | 375 | 52 | 0.63 | 34 | 2.15 | no |
| short | rsi_thrust | s20_a10_t10 | 375 | 53 | 0.64 | 35 | 2.01 | no |
| short | ema_cross | s20_a10_t10 | 375 | 64 | 0.85 | 50 | 1.90 | no |
| short | rsi_thrust | s15_a10_t10 | 375 | 53 | 0.70 | 36 | 1.87 | no |
| short | ema_cross | s15_a10_t10 | 375 | 64 | 0.88 | 50 | 1.84 | no |

Pooled combos passing IS and OOS: **21** of 150. 300 single cells were tested, so single-cell passes include multiple-testing luck.
