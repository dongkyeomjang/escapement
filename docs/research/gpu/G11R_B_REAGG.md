# G-11 작업 B — 기존 GPU 로그 재집계: 요청·token 단위 재사용 예측 오차, turn별 오차, 평가 구간 호출 수

판정 종류: **post_hoc**(측정 0, GPU 사용 0). 선등록 판정이 아니며 기존 판정을 바꾸지 않는다. 지시문: [THESIS_REVISION_GPU_DIRECTIVE.md](../THESIS_REVISION_GPU_DIRECTIVE.md) §4.

## 0. 정의·출처·재현

| 항목 | 값 |
|---|---|
| 대상 cell | GTASK11 N 20·22·24·26 (11 cell), GTASK20 N 25·28 (6), GTASK24 N 28·25 × GPU_BASE·GPU_KV (4, 10 replicate), GTASK25 N 24 × SHORT·LONG × GPU_LONG_BASE·GPU_LONG_KV (4). 25 cell, lifecycle 145개 = 각 verdict의 `used`(모두 본 측정, `.retry1` 0). 누락 lifecycle 0 |
| 관측 모집단 | 각 lifecycle 평가 창(`w0 ≤ sent_s < w1`)의 turn ≥ 1 요청, replicate 합산. 호출 수(§5)만 turn 0 포함 |
| 관측 token 비율 | [GPU_REUSE_SUPPLEMENT.md](GPU_REUSE_SUPPLEMENT.md) §1.1 cap 정의: Σ cached / Σ `min(⌊(이전 prompt + 이전 생성 − 1)/16⌋, ⌊(prompt − 1)/16⌋) × 16`. cached = client `cached_tokens`(없음 → 0은 server log에 details flag가 있을 때만). 요청 단위 = `cached > 0` 비율 |
| 관측 검증 | lifecycle마다 turn별 합 = `gpu_mt_measure.lifecycle_metrics`의 `reuse`·`hit_tokens`·`reusable_tokens`·`eval_requests`(assert, 145/145). cell 합산 = verdict 값 44/44 일치(GTASK11 reuse·token, GTASK20 reuse, GTASK24 `reuse_queue_report`, GTASK25 cell `reuse`·`token_reuse_ratio`) |
| 주 예측기 | GTASK11: **analytic**(`GPU_MULTITURN_PREREG.md` §5.1 "해석이 주"), sim LRU는 보조로 병기. GTASK20: **(1) `ctx`**(sim LRU + 문맥 인지 step 시간). GTASK24: `ctx`(`PREDICTIONS_B.json`). GTASK25: `ctx`의 c_long 판(`PREDICTIONS_C.json`). bound lo·hi 둘 다 |
| 오차 부호 | 예측 − 관측(judge와 같음). "lo / hi 평균"은 두 bound 예측의 산술평균에서 관측을 뺀 값 |
| 예측 token 비율의 출처 | GTASK11 analytic·sim LRU, GTASK24, GTASK25: 커밋된 예측 파일 값. **GTASK20: 예측 파일에 없음 → 같은 code(`predict_blind.StepCost("ctx")`, `gpu_mt_sim`)·같은 plan·같은 격자로 재계산** |
| turn별 예측 | 예측 파일에 turn별 값이 없으므로 모든 cell을 재계산했다. sim 예측기는 시뮬레이션 창 안 요청을 turn별로 나눴다. analytic은 code를 고치지 않고 마지막 고정점 반복의 `lru_survival` 호출 결과를 기록해 (u, gap) group → turn으로 나눴다(모집단 = plan 전체의 turn ≥ 1 요청, 창 개념 없음) |
| analytic token 비율의 정의 | 모형의 `token_reuse_ratio`는 요청별 생존 비율 E[k]/u의 **요청 평균**이고 Σ/Σ가 아니다. token 가중판(Σ E[k] / Σ u)을 `G11R_B_TURNS.csv`의 `pred_token_weighted_*`에 같이 두었다. 두 값의 차이는 turn별 최대 0.0033 |

### 0.1 재현 확인 (turn별 값을 쓰기 전에)

| 묶음 | 확인한 것 (재계산 == 커밋값, 정확히 같음) | 결과 |
|---|---|---|
| GTASK11 analytic | cell × bound 22개의 `reuse_rate`, `token_reuse_ratio` | 44/44 |
| GTASK11 sim LRU | 22개의 pooled `reuse_rate`·`token_reuse_ratio`, replicate별 `reuse_rate`·`token_reuse_ratio`·`requests_in_window` | 110/110 |
| GTASK20 `ctx` | 12개의 pooled `reuse` [hit, n], replicate별 `reuse_rate` | 24/24 |
| GTASK24 `ctx` | 8개의 pooled `reuse`, replicate별 `reuse`·`hit_tokens`·`reusable_tokens`·`requests_in_window`, pooled `token_reuse_ratio` | 48/48 |
| GTASK25 `ctx`(c_long) | 같은 항목 8개 cell × bound | 48/48 |
| 합계 | | **314/314, 실패 0** |
| analytic turn 분해의 합 | turn별 합 = 반환값 | 42/44. **GTASK11 N22 POOL+GRID hi**만 60회 반복 상한에서 미수렴(반환값 = 직전 값과 새 값의 평균)이라 분해 합이 반환값과 7.6 × 10⁻⁶(요청)·2.4 × 10⁻⁶(token) 다르다. 판정·표 숫자에 영향 없음 |
| 호출 수 | GTASK25 lifecycle 20개의 관측 `eval_requests`, 예측 `requests_in_window` lo/hi = `c_result/posthoc_timing.json` | 20/20 |

## 1. cell별 token 단위 재사용 비율의 예측 오차 (항목 1)

### 표 1 cell별 요청·token 단위 (관측 대 주 예측기, 오차 = 예측 − 관측, lo / hi)

| cell | 주 예측기 | 요청 관측 | 요청 예측 lo / hi | 요청 오차 lo / hi | token 관측 | token 예측 lo / hi | token 오차 lo / hi |
|---|---|---|---|---|---|---|---|
| GTASK11 N20 BASE | analytic | 0.856 (1,299/1,517) | 0.844 / 0.844 | -0.013 / -0.013 | 0.846 | 0.839 / 0.839 | -0.007 / -0.007 |
| GTASK11 N20 POOL | analytic | 0.905 (1,392/1,538) | 0.877 / 0.878 | -0.028 / -0.028 | 0.902 | 0.874 / 0.874 | -0.028 / -0.028 |
| GTASK11 N20 POOL+GRID | analytic | 0.909 (1,402/1,543) | 0.877 / 0.877 | -0.031 / -0.031 | 0.902 | 0.874 / 0.874 | -0.029 / -0.029 |
| GTASK11 N22 BASE | analytic | 0.817 (1,225/1,499) | 0.828 / 0.828 | +0.011 / +0.011 | 0.795 | 0.822 / 0.822 | +0.027 / +0.026 |
| GTASK11 N22 POOL | analytic | 0.900 (1,403/1,559) | 0.862 / 0.863 | -0.037 / -0.037 | 0.896 | 0.858 / 0.858 | -0.038 / -0.038 |
| GTASK11 N22 POOL+GRID | analytic | 0.898 (1,403/1,562) | 0.862 / 0.862 | -0.036 / -0.036 | 0.895 | 0.858 / 0.858 | -0.037 / -0.037 |
| GTASK11 N24 BASE | analytic | 0.669 (988/1,477) | 0.807 / 0.807 | +0.138 / +0.138 | 0.633 | 0.800 / 0.800 | +0.167 / +0.167 |
| GTASK11 N24 POOL | analytic | 0.852 (1,360/1,596) | 0.850 / 0.850 | -0.002 / -0.002 | 0.850 | 0.846 / 0.846 | -0.004 / -0.004 |
| GTASK11 N24 POOL+GRID | analytic | 0.854 (1,361/1,594) | 0.850 / 0.850 | -0.004 / -0.004 | 0.850 | 0.846 / 0.846 | -0.004 / -0.004 |
| GTASK11 N26 BASE | analytic | 0.450 (615/1,366) | 0.786 / 0.785 | +0.336 / +0.335 | 0.406 | 0.778 / 0.778 | +0.372 / +0.371 |
| GTASK11 N26 POOL | analytic | 0.804 (1,241/1,543) | 0.831 / 0.831 | +0.026 / +0.026 | 0.784 | 0.826 / 0.826 | +0.042 / +0.042 |
| GTASK20 N25 BASE | ctx | 0.475 (650/1,367) | 0.514 / 0.525 | +0.038 / +0.049 | 0.419 | 0.455 / 0.471 | +0.036 / +0.052 |
| GTASK20 N25 POOL | ctx | 0.765 (1,151/1,505) | 0.770 / 0.778 | +0.005 / +0.014 | 0.742 | 0.755 / 0.760 | +0.012 / +0.017 |
| GTASK20 N25 POOL+GRID | ctx | 0.762 (1,152/1,512) | 0.772 / 0.779 | +0.010 / +0.018 | 0.739 | 0.758 / 0.759 | +0.019 / +0.020 |
| GTASK20 N28 BASE | ctx | 0.366 (489/1,336) | 0.403 / 0.401 | +0.037 / +0.035 | 0.347 | 0.380 / 0.379 | +0.033 / +0.033 |
| GTASK20 N28 POOL | ctx | 0.658 (970/1,474) | 0.677 / 0.673 | +0.019 / +0.015 | 0.627 | 0.648 / 0.636 | +0.021 / +0.008 |
| GTASK20 N28 POOL+GRID | ctx | 0.658 (968/1,472) | 0.682 / 0.667 | +0.025 / +0.009 | 0.623 | 0.642 / 0.637 | +0.019 / +0.015 |
| GTASK24 N28 GPU_BASE | ctx | 0.215 (547/2,542) | 0.243 / 0.236 | +0.028 / +0.021 | 0.188 | 0.215 / 0.202 | +0.026 / +0.013 |
| GTASK24 N28 GPU_KV | ctx | 0.608 (1,734/2,850) | 0.628 / 0.633 | +0.020 / +0.025 | 0.569 | 0.592 / 0.591 | +0.023 / +0.022 |
| GTASK24 N25 GPU_BASE | ctx | 0.425 (1,157/2,725) | 0.466 / 0.457 | +0.041 / +0.032 | 0.385 | 0.422 / 0.409 | +0.037 / +0.024 |
| GTASK24 N25 GPU_KV | ctx | 0.788 (2,424/3,077) | 0.799 / 0.796 | +0.012 / +0.008 | 0.764 | 0.773 / 0.769 | +0.009 / +0.005 |
| GTASK25 N24 SHORT GPU_LONG_BASE | ctx(c_long) | 0.952 (1,528/1,605) | 0.955 / 0.953 | +0.003 / +0.001 | 0.951 | 0.954 / 0.951 | +0.003 / +0.001 |
| GTASK25 N24 SHORT GPU_LONG_KV | ctx(c_long) | 0.973 (1,579/1,623) | 0.975 / 0.972 | +0.002 / -0.001 | 0.972 | 0.974 / 0.972 | +0.002 / +0.000 |
| GTASK25 N24 LONG GPU_LONG_BASE | ctx(c_long) | 0.424 (412/971) | 0.474 / 0.476 | +0.049 / +0.052 | 0.389 | 0.444 / 0.429 | +0.054 / +0.039 |
| GTASK25 N24 LONG GPU_LONG_KV | ctx(c_long) | 0.751 (832/1,108) | 0.780 / 0.776 | +0.029 / +0.025 | 0.708 | 0.758 / 0.741 | +0.050 / +0.033 |

관찰:
- GTASK25 4 cell의 값은 GTASK25 기록의 재사용 표와 같다(재계산이 아니라 같은 관측·커밋 예측).
- `ctx` 예측기(GTASK20·24·25, 14 cell × lo·hi)의 token 오차는 +0.0003 ~ +0.054로 28개 모두 양(과대 예측)이다. 요청 단위 오차는 −0.0007 ~ +0.052이다(음은 SHORT/GPU_LONG_KV hi 하나).
- analytic(GTASK11)은 붕괴 cell BASE N24·N26에서 요청 +0.138·+0.336, token +0.167·+0.372로 크게 과대 예측한다. 같은 cell에서 sim LRU는 요청 +0.08·+0.19~0.21, token +0.09·+0.21~0.22이다(§1.1).

### 1.1 GTASK11 보조 예측기 sim LRU (판정 주체 아님)

| cell | 요청 예측 lo / hi | 요청 오차 lo / hi | token 예측 lo / hi | token 오차 lo / hi |
|---|---|---|---|---|
| GTASK11 N20 BASE | 0.857 / 0.857 | +0.001 / +0.000 | 0.852 / 0.852 | +0.006 / +0.005 |
| GTASK11 N20 POOL | 0.904 / 0.905 | -0.002 / -0.000 | 0.900 / 0.900 | -0.002 / -0.002 |
| GTASK11 N20 POOL+GRID | 0.900 / 0.903 | -0.009 / -0.005 | 0.899 / 0.899 | -0.004 / -0.004 |
| GTASK11 N22 BASE | 0.849 / 0.848 | +0.032 / +0.031 | 0.841 / 0.837 | +0.046 / +0.042 |
| GTASK11 N22 POOL | 0.895 / 0.899 | -0.005 / -0.001 | 0.890 / 0.893 | -0.006 / -0.003 |
| GTASK11 N22 POOL+GRID | 0.892 / 0.897 | -0.006 / -0.002 | 0.891 / 0.891 | -0.004 / -0.005 |
| GTASK11 N24 BASE | 0.753 / 0.751 | +0.084 / +0.082 | 0.728 / 0.725 | +0.095 / +0.092 |
| GTASK11 N24 POOL | 0.861 / 0.863 | +0.009 / +0.011 | 0.859 / 0.859 | +0.010 / +0.009 |
| GTASK11 N24 POOL+GRID | 0.862 / 0.862 | +0.009 / +0.008 | 0.858 / 0.859 | +0.008 / +0.009 |
| GTASK11 N26 BASE | 0.657 / 0.637 | +0.207 / +0.187 | 0.628 / 0.612 | +0.221 / +0.206 |
| GTASK11 N26 POOL | 0.833 / 0.835 | +0.029 / +0.031 | 0.826 / 0.827 | +0.042 / +0.043 |

## 2. 요청 단위 오차 대 token 단위 오차 (항목 3)

| cell | 요청 오차 | token 오차 | token − 요청 | \|token\| > \|요청\| |
|---|---|---|---|---|
| GTASK11 N20 BASE | -0.013 | -0.007 | +0.005 | 아니오 |
| GTASK11 N20 POOL | -0.028 | -0.028 | -0.000 | 예 |
| GTASK11 N20 POOL+GRID | -0.031 | -0.029 | +0.003 | 아니오 |
| GTASK11 N22 BASE | +0.011 | +0.027 | +0.015 | 예 |
| GTASK11 N22 POOL | -0.037 | -0.038 | -0.001 | 예 |
| GTASK11 N22 POOL+GRID | -0.036 | -0.037 | -0.002 | 예 |
| GTASK11 N24 BASE | +0.138 | +0.167 | +0.029 | 예 |
| GTASK11 N24 POOL | -0.002 | -0.004 | -0.002 | 예 |
| GTASK11 N24 POOL+GRID | -0.004 | -0.004 | -0.001 | 예 |
| GTASK11 N26 BASE | +0.335 | +0.371 | +0.036 | 예 |
| GTASK11 N26 POOL | +0.026 | +0.042 | +0.016 | 예 |
| GTASK20 N25 BASE | +0.044 | +0.044 | +0.000 | 예 |
| GTASK20 N25 POOL | +0.009 | +0.015 | +0.005 | 예 |
| GTASK20 N25 POOL+GRID | +0.014 | +0.019 | +0.005 | 예 |
| GTASK20 N28 BASE | +0.036 | +0.033 | -0.003 | 아니오 |
| GTASK20 N28 POOL | +0.017 | +0.015 | -0.002 | 아니오 |
| GTASK20 N28 POOL+GRID | +0.017 | +0.017 | +0.000 | 예 |
| GTASK24 N28 GPU_BASE | +0.025 | +0.020 | -0.005 | 아니오 |
| GTASK24 N28 GPU_KV | +0.022 | +0.023 | +0.000 | 예 |
| GTASK24 N25 GPU_BASE | +0.037 | +0.031 | -0.006 | 아니오 |
| GTASK24 N25 GPU_KV | +0.010 | +0.007 | -0.003 | 아니오 |
| GTASK25 N24 SHORT GPU_LONG_BASE | +0.002 | +0.002 | +0.000 | 예 |
| GTASK25 N24 SHORT GPU_LONG_KV | +0.001 | +0.001 | +0.001 | 예 |
| GTASK25 N24 LONG GPU_LONG_BASE | +0.051 | +0.047 | -0.004 | 아니오 |
| GTASK25 N24 LONG GPU_LONG_KV | +0.027 | +0.042 | +0.015 | 예 |


관찰:
- 25 cell 중 요청·token 오차의 부호가 다른 cell은 0개다. |token − 요청| 최대는 0.036(GTASK11 N26 BASE, analytic)이다.
- |token 오차| > |요청 오차|인 cell: analytic 11 cell 중 9, `ctx` 14 cell 중 8(GTASK20 4/6, GTASK24 1/4, GTASK25 3/4). 이 중 여러 cell은 차이가 0.001 이하다. `ctx`에서 token 오차가 요청 오차보다 0.006 이상 큰 cell은 GTASK25 LONG/GPU_LONG_KV(+0.015) 하나이고, 반대로 0.003 이상 작은 cell이 4개다(GTASK20 N28 BASE, GTASK24 N28·N25 GPU_BASE, GTASK25 LONG/GPU_LONG_BASE).
- token 오차가 요청 오차보다 0.015 이상 큰 cell: GTASK11 N22 BASE(+0.015)·N24 BASE(+0.029)·N26 BASE(+0.036)·N26 POOL(+0.016)(analytic), GTASK25 LONG/GPU_LONG_KV(+0.015).
- 해석(파생): token 오차가 요청 오차와 갈라지는 곳은 부분 재사용(0 < cached < 재사용 가능)이 늘어나는 cell — 붕괴 BASE와 긴 문맥 — 이다. 부분 재사용 비율은 GPU_REUSE_SUPPLEMENT §1.4와 GTASK25(LONG/KV 관측 0.071, 예측 0.049/0.056)에 있다.

## 3. turn 번호별 오차 (항목 2)

turn별 전체 표(25 cell × turn 1–7, 주 예측기 175행 + GTASK11 sim LRU 77행)는 [G11R_B_TURNS.csv](G11R_B_TURNS.csv)에 있다. 열: 관측 n·hit·Σcached·Σ재사용 가능·평균 prompt(= 문맥 길이), 예측 lo/hi의 n·요청·token(요청 평균·token 가중)·평균 prompt, 오차. 아래는 cell별 요약이다.

| cell | 평균 문맥 turn 1 → 7 | 요청 오차 turn 1–3 / 5–7 평균 | 요청 r | 요청 기울기 (/1k token) | token 오차 turn 1–3 / 5–7 평균 | token r | token 기울기 (/1k token) | turn별 요청 관측의 이항 SE 범위 |
|---|---|---|---|---|---|---|---|---|
| GTASK11 N20 BASE | 1384 → 2258 | -0.003 / -0.034 | -0.57 | -0.0508 | +0.003 / -0.023 | -0.53 | -0.0411 | 0.020–0.026 |
| GTASK11 N20 POOL | 1382 → 2260 | -0.025 / -0.038 | -0.37 | -0.0248 | -0.023 / -0.039 | -0.42 | -0.0304 | 0.017–0.022 |
| GTASK11 N20 POOL+GRID | 1383 → 2260 | -0.031 / -0.044 | -0.32 | -0.0206 | -0.026 / -0.039 | -0.36 | -0.0217 | 0.017–0.023 |
| GTASK11 N22 BASE | 1343 → 2261 | +0.011 / +0.006 | -0.33 | -0.0218 | +0.026 / +0.025 | -0.21 | -0.0132 | 0.024–0.028 |
| GTASK11 N22 POOL | 1340 → 2258 | -0.033 / -0.043 | -0.31 | -0.0176 | -0.032 / -0.045 | -0.49 | -0.0225 | 0.016–0.023 |
| GTASK11 N22 POOL+GRID | 1339 → 2260 | -0.030 / -0.038 | -0.30 | -0.0152 | -0.029 / -0.043 | -0.52 | -0.0276 | 0.018–0.023 |
| GTASK11 N24 BASE | 1356 → 2261 | +0.139 / +0.137 | -0.15 | -0.0200 | +0.178 / +0.163 | -0.26 | -0.0393 | 0.029–0.036 |
| GTASK11 N24 POOL | 1354 → 2272 | +0.011 / -0.018 | -0.62 | -0.0576 | +0.015 / -0.023 | -0.70 | -0.0700 | 0.021–0.028 |
| GTASK11 N24 POOL+GRID | 1352 → 2267 | +0.004 / -0.020 | -0.59 | -0.0579 | +0.010 / -0.022 | -0.64 | -0.0663 | 0.021–0.028 |
| GTASK11 N26 BASE | 1329 → 2273 | +0.352 / +0.318 | -0.36 | -0.0312 | +0.377 / +0.354 | -0.11 | -0.0103 | 0.034–0.038 |
| GTASK11 N26 POOL | 1330 → 2272 | +0.039 / +0.013 | -0.43 | -0.0322 | +0.057 / +0.029 | -0.35 | -0.0320 | 0.026–0.028 |
| GTASK20 N25 BASE | 1361 → 2280 | +0.041 / +0.043 | +0.25 | +0.0226 | +0.040 / +0.047 | +0.33 | +0.0248 | 0.035–0.038 |
| GTASK20 N25 POOL | 1363 → 2272 | +0.008 / +0.015 | +0.17 | +0.0068 | +0.013 / +0.019 | +0.36 | +0.0084 | 0.027–0.030 |
| GTASK20 N25 POOL+GRID | 1362 → 2265 | +0.011 / +0.021 | +0.52 | +0.0242 | +0.013 / +0.028 | +0.51 | +0.0273 | 0.028–0.030 |
| GTASK20 N28 BASE | 1355 → 2264 | +0.025 / +0.046 | +0.51 | +0.0275 | +0.029 / +0.035 | +0.05 | +0.0016 | 0.033–0.040 |
| GTASK20 N28 POOL | 1353 → 2267 | +0.018 / +0.021 | +0.21 | +0.0074 | +0.017 / +0.013 | -0.10 | -0.0052 | 0.031–0.037 |
| GTASK20 N28 POOL+GRID | 1357 → 2270 | +0.015 / +0.017 | +0.08 | +0.0031 | +0.016 / +0.018 | +0.03 | +0.0010 | 0.030–0.037 |
| GTASK24 N28 GPU_BASE | 1362 → 2277 | +0.022 / +0.023 | -0.13 | -0.0061 | +0.014 / +0.022 | +0.06 | +0.0023 | 0.020–0.024 |
| GTASK24 N28 GPU_KV | 1356 → 2286 | +0.036 / +0.009 | -0.86 | -0.0437 | +0.035 / +0.013 | -0.96 | -0.0381 | 0.023–0.026 |
| GTASK24 N25 GPU_BASE | 1347 → 2257 | +0.027 / +0.046 | +0.82 | +0.0284 | +0.022 / +0.035 | +0.72 | +0.0222 | 0.024–0.027 |
| GTASK24 N25 GPU_KV | 1346 → 2258 | +0.011 / +0.010 | -0.21 | -0.0058 | +0.007 / +0.006 | -0.26 | -0.0050 | 0.018–0.020 |
| GTASK25 N24 SHORT GPU_LONG_BASE | 1364 → 2238 | +0.002 / +0.001 | +0.15 | +0.0025 | +0.001 / +0.001 | +0.10 | +0.0011 | 0.012–0.018 |
| GTASK25 N24 SHORT GPU_LONG_KV | 1366 → 2243 | -0.000 / +0.001 | +0.40 | +0.0024 | +0.002 / +0.001 | -0.54 | -0.0024 | 0.008–0.015 |
| GTASK25 N24 LONG GPU_LONG_BASE | 1858 → 5734 | +0.046 / +0.059 | +0.26 | +0.0037 | +0.031 / +0.049 | +0.50 | +0.0061 | 0.039–0.047 |
| GTASK25 N24 LONG GPU_LONG_KV | 1856 → 5741 | +0.023 / +0.024 | +0.27 | +0.0032 | +0.023 / +0.048 | +0.74 | +0.0093 | 0.032–0.036 |


관찰:
- 짧은 문맥 묶음(GTASK11·20·24, GTASK25 SHORT): turn 1 → 7에서 평균 문맥은 약 1,350 → 2,270 token이다. 오차와 문맥의 상관은 cell마다 부호가 다르다. analytic(GTASK11)은 11/11 cell에서 음(turn이 늘수록 예측이 관측보다 더 낮아지는 쪽), `ctx`는 GTASK20에서 요청 6/6이 양, GTASK24는 섞여 있다. 기울기 크기는 1k token당 |0.07| 이하다.
- turn별 관측 요청 재사용률의 이항 SE는 0.008–0.047이다(replicate 군집을 무시한 값이라 실제 불확실성은 더 크다). 짧은 문맥 묶음의 turn 간 오차 변동은 이 SE와 같은 크기다.
- 긴 문맥(GTASK25 LONG, turn 1 → 7 문맥 약 1,860 → 5,740): 7개 turn 모두 token 오차가 양(+0.013 ~ +0.069)이다. token 오차의 문맥 상관은 r = +0.50(BASE), +0.74(KV)이다. turn 1–3 평균 → 5–7 평균은 +0.031 → +0.049(BASE), +0.023 → +0.048(KV)이다. 요청 단위는 상관이 약하다(r = +0.26, +0.27).
- 판정 아님: turn별 추세의 유의성 검정은 선등록하지 않았고, 7점 상관은 그 자체로 불확실하다. "문맥이 길어질수록 오차가 커진다"는 LONG의 token 단위에서만 방향이 보이고, 짧은 문맥 묶음에서는 보이지 않는다(관찰).

## 4. GTASK25 SHORT 대 LONG, 같은 turn (항목 4)

같은 plan(첫 prompt·생성·도구 대기·text seed 동일)에서 이후 segment만 8 대 512 token이다.

| 구성 | turn | 평균 문맥 SHORT / LONG | 요청 관측 S / L | 요청 오차 S / L | token 관측 S / L | token 오차 S / L |
|---|---|---|---|---|---|---|
| GPU_LONG_BASE | 1 | 1364 / 1858 | 0.946 / 0.437 | +0.002 / +0.045 | 0.942 / 0.437 | +0.002 / +0.028 |
| GPU_LONG_BASE | 2 | 1508 / 2476 | 0.966 / 0.414 | -0.006 / +0.064 | 0.961 / 0.401 | -0.003 / +0.040 |
| GPU_LONG_BASE | 3 | 1662 / 3142 | 0.911 / 0.412 | +0.010 / +0.028 | 0.906 / 0.388 | +0.006 / +0.025 |
| GPU_LONG_BASE | 4 | 1807 / 3795 | 0.963 / 0.456 | +0.004 / +0.046 | 0.960 / 0.408 | +0.006 / +0.069 |
| GPU_LONG_BASE | 5 | 1957 / 4447 | 0.963 / 0.447 | -0.003 / +0.073 | 0.961 / 0.420 | -0.003 / +0.054 |
| GPU_LONG_BASE | 6 | 2102 / 5109 | 0.955 / 0.400 | +0.002 / +0.029 | 0.959 / 0.354 | +0.003 / +0.033 |
| GPU_LONG_BASE | 7 | 2238 / 5734 | 0.964 / 0.393 | +0.004 / +0.076 | 0.960 / 0.358 | +0.002 / +0.060 |
| GPU_LONG_KV | 1 | 1366 / 1856 | 0.987 / 0.778 | -0.002 / +0.018 | 0.977 / 0.764 | +0.004 / +0.027 |
| GPU_LONG_KV | 2 | 1506 / 2495 | 0.971 / 0.733 | +0.000 / +0.028 | 0.971 / 0.714 | +0.000 / +0.030 |
| GPU_LONG_KV | 3 | 1665 / 3148 | 0.943 / 0.711 | +0.002 / +0.025 | 0.939 / 0.688 | +0.001 / +0.013 |
| GPU_LONG_KV | 4 | 1807 / 3797 | 0.980 / 0.723 | +0.003 / +0.045 | 0.981 / 0.694 | +0.002 / +0.051 |
| GPU_LONG_KV | 5 | 1955 / 4448 | 0.975 / 0.778 | -0.002 / -0.003 | 0.974 / 0.724 | +0.000 / +0.030 |
| GPU_LONG_KV | 6 | 2105 / 5101 | 0.978 / 0.757 | +0.003 / +0.030 | 0.980 / 0.698 | +0.001 / +0.051 |
| GPU_LONG_KV | 7 | 2243 / 5741 | 0.980 / 0.794 | +0.001 / +0.045 | 0.980 / 0.707 | +0.001 / +0.064 |


관찰:
- 같은 turn 14쌍(2 구성 × 7 turn)에서 LONG 오차 > SHORT 오차: 요청 13/14(예외 GPU_LONG_KV turn 5: −0.003 대 −0.002), token 14/14.
- SHORT 오차는 모든 turn에서 |요청| ≤ 0.010, |token| ≤ 0.006이다. LONG 오차는 요청 −0.003 ~ +0.076, token +0.013 ~ +0.069다.
- 교란(해석): 두 조건은 문맥 길이만 다르게 **요청**했지만, 그 결과 같은 N·같은 pool에서 cache 압력 상태가 다르다(관측 재사용 SHORT 0.95–0.97 대 LONG 0.42–0.75). 같은 turn 비교는 "문맥 길이"와 "그 문맥이 만든 압력 수준"을 분리하지 못한다. GTASK25의 사후 진단(시간 입력 11–13 % 느림, 사건 재생 5,307/5,307 일치)과 같은 방향의 관찰이다.

## 5. 평가 구간 호출 수 (항목 5)

관측 = 평가 창 안에서 보낸 요청 수(`lifecycle_metrics.eval_requests`, turn 0 포함, 비용 모형과 무관). 예측 = 주 예측기 시뮬레이션 창의 `requests_in_window`(커밋값, 재계산 일치). 비 = KV / BASE, 같은 plan(replicate)끼리 짝. replicate별 값은 [G11R_B_CALLS.csv](G11R_B_CALLS.csv), 짝 비는 [G11R_B_CALL_RATIOS.csv](G11R_B_CALL_RATIOS.csv).

| 묶음 | 조건 | rep | 관측 BASE 합 (범위) | 관측 KV 합 (범위) | 관측 비 KV/BASE 합산 | 관측 비 중앙 (범위) | 예측 BASE 합 lo / hi | 예측 KV 합 lo / hi | 예측 비 합산 lo / hi | 비 오차 lo / hi |
|---|---|---|---|---|---|---|---|---|---|---|
| GTASK24 | N25 | 10 | 3,118 (274–351) | 3,507 (307–374) | 1.1248 | 1.1379 (1.017–1.266) | 3,259 / 3,217 | 3,611 / 3,582 | 1.1080 / 1.1135 | -0.0168 / -0.0113 |
| GTASK24 | N28 | 10 | 2,911 (268–338) | 3,256 (275–361) | 1.1185 | 1.1226 (1.026–1.197) | 3,052 / 2,995 | 3,388 / 3,360 | 1.1101 / 1.1219 | -0.0084 / +0.0034 |
| GTASK25 | N24 LONG_TOOL | 5 | 1,100 (185–254) | 1,258 (215–280) | 1.1436 | 1.1024 (1.087–1.297) | 1,227 / 1,205 | 1,384 / 1,351 | 1.1280 / 1.1212 | -0.0157 / -0.0225 |
| GTASK25 | N24 SHORT_TOOL | 5 | 1,824 (355–373) | 1,843 (361–376) | 1.0104 | 1.0080 (1.003–1.025) | 1,885 / 1,879 | 1,898 / 1,884 | 1.0069 / 1.0027 | -0.0035 / -0.0078 |

관찰:
- 호출 수의 비(KV/BASE, 합산): GTASK24 N28 1.119, N25 1.125, GTASK25 LONG 1.144, SHORT 1.010. 예측 비의 오차는 −0.023 ~ +0.003이다.
- 절대 호출 수는 예측이 관측보다 많다(lo 기준 BASE/KV): GTASK24 N28 +4.8 %/+4.1 %, N25 +4.5 %/+3.0 %, GTASK25 SHORT +3.3 %/+3.0 %, LONG **+11.5 %/+10.0 %**. 비의 오차가 절대 수의 오차보다 작은 것은 두 구성에서 같은 방향으로 과대이기 때문이다(파생).
- LONG의 절대 호출 수 과대(10–12 %)는 GTASK25 사후 진단 3의 시간 입력 오차(관측 wall/호출 ÷ sim = 1.115–1.125)와 크기가 같다.
- 지시문 §5.5의 기준([0.97, 1.03] 안이면 호출 수 비가 정보 없음)을 이 묶음에 대 보면 SHORT(1.010)만 그 안이다(참고, 판정 아님).

## 6. 할 수 없었던 것·주의

| 항목 | 상태 |
|---|---|
| raw 누락 | 없음(145/145 lifecycle 읽음) |
| GTASK11 analytic의 창 기반 turn별 예측 | 모형에 평가 창이 없다. plan 전체 turn ≥ 1 요청에 대한 turn별 값이다. 예측 평균 문맥도 plan 전체 기준이다 |
| GTASK11 analytic N22 POOL+GRID hi | 60회 반복 상한 미수렴(§0.1). turn 분해는 마지막 반복 기준이며 반환값과 ≤ 7.6 × 10⁻⁶ 차 |
| turn별 불확실성 | replicate 군집을 반영한 CI는 계산하지 않았다(사전 규칙 없음). 이항 SE만 참고로 둔다 |
| GTASK11·20의 호출 수 | 지시문 항목 5 범위(GTASK24·25)만 표로 냈다. 값은 재계산 JSON에 있다 |

## 7. 산출물과 재현 정보

| 파일 | SHA256 |
|---|---|
| `experiments/gpu/g11r/b/reagg_b.py` (계산) | `c997f8efd81f7e55dd659486478b53383c5155562659fd2881d15c8b130704bd` |
| `experiments/gpu/g11r/b/tables_b.py` (이 문서의 표) | `1e8b17010a04a57d7d1c651ff2a7240c5a7740ddd45071341f79685b2d1eeff6` |
| `experiments/gpu/g11r/b/reagg_b.json` (전체 결과, 재현 확인 318건 포함) | `26c20a85e64422633a0bd707deae5553d4b53308f36e4da26948d6a1e8927f0b` |
| [G11R_B_CELLS.csv](G11R_B_CELLS.csv) (§1·§2) | `2feba7aed8acb707c69ae542748068fc0e74500e18555ecf845eff09366b2bd8` |
| [G11R_B_TURNS.csv](G11R_B_TURNS.csv) (§3·§4) | `1deba8d3b3641e7fae09ea6f9952ed47950dacbf4f03c310267ee1776056f9cf` |
| [G11R_B_CALLS.csv](G11R_B_CALLS.csv) (§5 replicate별) | `8e2df3798afcf3fd3c7455da99d9f956b1c2b11a33369fbd0029b116b42c2b3c` |
| [G11R_B_CALL_RATIOS.csv](G11R_B_CALL_RATIOS.csv) (§5 짝 비) | `aec23ed371467998704dbfaf580a45e65e5e61b22b63cb53b9f444772febcf2a` |
| [G11R_B_REPRO.csv](G11R_B_REPRO.csv) (§0.1) | `98cb16c0ab26da132f56e5f868b43eb0cd8268786d7cf0cb3d2f5c43f3dfb1fc` |

입력 SHA256:

| 입력 | SHA256 |
|---|---|
| `experiments/gpu/multiturn/plans/PREDICTIONS.json` (GTASK11) | `1be9a99129d245646b493e95b6fd3e7c71a45f9a64a8dd6fc917da30601e3a56` |
| `results/gpu/multiturn/main/20260930T1411Z/verdict.json` (비추적) | `12af692b185e73d0cced6b6ae53da23c501808a77d33e79ecd3231b002c7a9d8` |
| `experiments/gpu/multiturn/plans/blind/PREDICTIONS_BLIND.json` (GTASK20) | `ee6ddc0734aedc85373b7cfb830b0f645401d14199d06fa55ae968b04e7dbc07` |
| `results/gpu/multiturn/blind/20261002T0655Z/verdict.json` (비추적) | `a6609d1eae06d43ffa9f490014f4c61fe7144935a5b35022dc6c7ce22f7857d6` |
| `experiments/gpu/g10/plans_b/PREDICTIONS_B.json` (GTASK24) | `0d1abec1c980c902a6992c2c22e9c78c2963a083a1b96e94c4215d5afae86b82` |
| `experiments/gpu/g10/b_result/verdict.json` | `cd6ca71c1f07872707a6c8205e9d1e29234a600eeae1fa948ea24b40a6e9130e` |
| `experiments/gpu/g10/plans_c/PREDICTIONS_C.json` (GTASK25) | `be0536f7f83537deb01184633f52dbf1cf75c10d0aed84c152211223feacb09d` |
| `experiments/gpu/g10/c_result/verdict.json` | `5c08718bcdc5ad54b56936c2e04b8311bd9001a338cfea2bc9136dfd93012e84` |
| `experiments/gpu/g10/c_result/posthoc_timing.json` | `7e0d2f0064052897258255ca8444c125938840eb1f880755b39d131bb261f58e` |
| `experiments/gpu/multiturn/gpu_mt_sim.py` | `31c237ac5c6a99c06ce7cdb818c943f47996f836bd3a7a18a8025b1f7cd4a781` |
| `experiments/gpu/multiturn/gpu_mt_model.py` | `41c3418e36771f306b8bc1f42c991144928aafcd633b612c29d50342178d2b08` |
| `experiments/gpu/multiturn/gpu_mt_measure.py` | `cf3bcd1db3507ca2ba5695964c71efe4d7be013c9af5d0f914ff265f45c89397` |
| `experiments/gpu/multiturn/gpu_cost.py` | `1bbfcd6f560aca4f43c803ef527c996802d77184366c2044dad2dfc108e58e5e` |
| `experiments/gpu/multiturn/predict_mt.py` | `49a737c3d14495b0f12268e2bcc3a2cae68b33fbf7f851db4f51c5fda5dca56f` |
| `experiments/gpu/multiturn/predict_blind.py` | `6e2f6c71418e643c06a9d68e5c5c8c24124bf9006a4c6e0aa9d3d368bb8079d1` |
| `experiments/gpu/g10/predict_b.py` | `e0d090620e3d8196ebb205795a5a64b3520950e0f40587405de266ad50d7caf6` |
| `experiments/gpu/g10/predict_c.py` | `1f72de8a384aa80f65f490031786f2d627ce5c5b30c0aa3c1e46cec7ad378764` |
| `experiments/gpu/multiturn/selection/selection.json` | `11eecd582d250c865fdcd4da87507e9401b7402fa47255550b2ab846cdc7065c` |
| `experiments/gpu/multiturn/selection/blind_grids.json` | `89711af9fe437fd3f1d7126f9d7c074d2d705f29af0d9c65601437cf777e8339` |
| raw lifecycle 145개의 `requests.jsonl`·`windows.json`·`server.log`·`provenance.json` SHA256 열의 SHA256 (경로 목록은 JSON `raw_lifecycles`) | `853f27acb61ca830ccff9e02494eb5a040948bdf040506ab93bdc9130207b68d` |

- raw run dir(비추적): `results/gpu/multiturn/main/20260930T1411Z/`, `results/gpu/multiturn/blind/20261002T0655Z/`, `results/gpu/g10/b/chain_20261008T1232Z/`, `results/gpu/g10/c/chain_20261008T1232Z/`
- 실행: git HEAD `705e053c60f38888706eee0630e19704d9b3dfb6`(`gpu-a6000`, 계산 시점) + 이 작업 파일, Python 3.12.13(`/home/csdc/kyeom/envs/vllm-0.22.0`), `env -u PYTHONPATH`, CPU 12 process, GPU 사용 0. 소요 약 4분.

```bash
P=/home/csdc/kyeom/envs/vllm-0.22.0/bin/python
env -u PYTHONPATH $P experiments/gpu/g11r/b/reagg_b.py --out <abs>/experiments/gpu/g11r/b/reagg_b.json \
    --csv-dir <abs>/docs/research/gpu --jobs 12
python3 experiments/gpu/g11r/b/tables_b.py experiments/gpu/g11r/b/reagg_b.json
```
