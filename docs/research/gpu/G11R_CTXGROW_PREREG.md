# G-11(12/05) 작업 A·C — 문맥 증가 워크로드 `CTXGROW`의 사전 선택 검증과 두 모형 사전 비교 선등록

작성: 2026-12-06(UTC), GPU 무인 실행 호출 1. 지시문: [THESIS_REVISION_GPU_DIRECTIVE.md](../THESIS_REVISION_GPU_DIRECTIVE.md)(이하 지시문) §3·§5. 기록 TASK는 GTASK30(측정·판정 후 작성)이다. 상태 파일: [G11_STATUS.md](G11_STATUS.md).

**이 문서, plan 20개, 구성, 두 모형의 동결 예측, 추천 구성, 순서표, 판정 script, driver를 측정 전에 한 commit으로 남긴다.** 측정은 이 commit 뒤에만 시작한다(연구 원칙 16). 측정 뒤에는 기준·예측·driver를 고치지 않는다.

**이름 주의**: 이 branch에는 2026-10-09의 다른 GPU 지시문 "G-11"(GTASK26–29, `G11_B/C/D_PREREG.md`, `experiments/gpu/g11/`)이 있다. 이번 작업은 12/05 지시문이며 파일 접두어를 `G11R`/`g11r`로, GTASK 번호를 30부터 쓴다([G11_STATUS.md](G11_STATUS.md) "이름 충돌 주의"). 10/09 묶음의 수정 시간 모형(γ·Σq·L)은 지시문 §1.5에 따라 이번 주 예측기에 넣지 않는다.

## 1. 워크로드 `CTXGROW` (지시문 §3.1)

- 생성기: `experiments/gpu/g11r/cg_plan.py`(`src/continuum`은 고치지 않고 같은 `MultiTurnPlan`을 만든다). GTASK09/11/20 법칙(첫 segment U(800, 1600), 생성 U(32, 256), 8 turn, slot당 16 session, 첫 session은 1 + randrange(8) turn, toolmix 도구 대기 상한 60 s)에서 **이후 turn segment만 바꾼다**: turn k ≥ 1의 segment = 직전 turn 뒤에 뽑힌 도구 대기 W의 구간(`[0, 0.1)`, `[0.1, 1)`, `[1, 5)`, `[5, 60)`, `≥ 60` s; 상한 60 s로 잘린 값은 마지막 구간)의 경험적 역 CDF(`docs/research/tracelab/segment_by_wait_band.json`, 1 % 격자, 백분위 사이 선형 보간)에 `rng.random()` 하나를 넣은 값을 반올림하고 `[8, 512]`로 자른다. session별 난수 순서는 `generate_plan`과 같다(segment, 생성, 대기).
- seed: `20271200 + 20·N + r`(기존 GPU·NPU plan seed와 겹치지 않음을 `experiments/` 전체 grep으로 확인). `cycle_s`(stagger·창 규칙)는 plan마다 해석 v1 GPU 인스턴스로 4,379 block(= GPU_LONG_KV), 기본 격자, lo에서 정한다(G10 C 규칙, Δ와 무관).
- 법칙 최대 문맥 W = 1,600 + 7 × (512 + 256) + 256 = **7,232 ≤ 8,192**. 선택된 plan 20개의 최대 prompt + 생성은 5,689–6,399, 이후 segment 평균 254.7–272.6 token(중앙 172–221), 512에서 잘린 비율 33–37 %, 8 미만이라 8로 올린 비율 약 2 %.
- **축소 사실(결과 문서에 그대로 적는다)**: 상한 512는 8 turn이 8,192 안에 들게 하려는 값이다. 실제 도구 재도착 쌍의 65.2 %가 512 이하이고 상한은 덧붙인 token 질량의 21.3 %만 남긴다(`tracelab/CONTEXT_GROWTH.md` §6). 실제 세션 문맥(중앙 130,348 token)은 이 시스템 상한보다 한 자릿수 이상 크다. 입력표의 W는 한 호출이 낸 도구들의 경과 시간이고 plan의 대기는 도구 호출 단위 표본이므로 구간 대응은 근사다.

## 2. 용량과 후보 구성 (지시문 §3.3)

| 이름 (runner) | KV pool (block) | capture 격자 | 역할 |
|---|---|---|---|
| `BASE` (`CG_BASE`) | **3,617** = 1 + 8 × ⌈7,232/16⌉ | (1, 2, 4, 8, 16) | 기준. active 요청 preemption이 구조적으로 불가(G10 C §2와 같은 계산). plan별 필요 block 2,849–3,201 |
| `POOL` (`CG_POOL`) | **4,117** = BASE + Δ, Δ = 500 | (1, 2, 4, 8, 16) | 단순 용량 확장 |
| `POOL+GRID` (`CG_POOL+GRID`) | 4,117 | **(1, 5, 7, 8, 16)** (N24·N30 같음) | GTASK08 선정 규칙 6: POOL·lo 해석 h 위 B3 DP, 폭 ≤ 8에서 4개 + 16 |
| `POOL2` (`CG_POOL2`) | **4,617** = BASE + 2Δ | (1, 2, 4, 8, 16) | 용량을 더 늘린 경우 |

- `max_num_seqs` 8, `--max-num-batched-tokens` 2,048, block 16. 파일 `experiments/gpu/g11r/plans/CONFIGS.json`, runner는 `experiments/gpu/multiturn/configs.py`의 `CG_*` 분기로 읽는다.
- **Δ 결정(규칙, `predict_cg.py`)**: 먼저 762(GPU_LONG_KV − GPU_LONG_BASE). 두 N의 POOL 예측 재사용률(lo·hi)이 [0.4, 0.9] 밖이면 Δ = 500, 1,000, 381, 1,524 순으로 시도한다. 762에서 N24 POOL이 0.908 / 0.911로 상한을 넘었고 500에서 0.888 / 0.891, N30 0.773 / 0.776으로 범위 안 → **Δ = 500**.
- `POOL2+GRID`는 넣지 않는다(일정; 후보 집합은 네 개로 닫는다).

## 3. N 선택 (지시문 §3.4)

규칙: 후보 N의 plan r0–r4, BASE, 주 예측기의 합산 재사용률(hit / turn ≥ 1, 5 plan 합). `N_A` = lo·hi 모두 [0.75, 0.85]이면서 lo/hi 평균이 0.80에 가장 가까운 N, `N_S` = [0.40, 0.60]이면서 0.50에 가장 가까운 N(동률이면 작은 N).

- **개정(측정 전, 사실 기록)**: 처음 scan 범위 10–26에서는 BASE 재사용률이 모두 0.83 이상이라 `N_S`가 없었다. 측정 전에 범위를 10–40으로 넓히고, 그 김에 `cycle_s` 기준 구성을 "POOL(Δ에 따라 바뀜)"에서 "4,379 block 고정"으로 바꿔 Δ를 바꿔도 plan이 같게 했다(Δ = 762에서는 두 규칙이 같은 값이라 이미 만든 plan은 그대로 유효). 지시문은 "문맥이 길어져 기존보다 낮은 N에서 포화할 것"이라 예상했으나, 이 시뮬레이터는 반대로 N ≈ 29–31에서 붕괴를 예측한다(BASE pool 3,617 block = 57,856 token이 GTASK11의 1,900 block보다 크다).
- 결과: **`N_A` = 24**(BASE 0.835 / 0.836; 26은 0.840 / 0.836, 25는 hi 0.851로 범위 밖), **`N_S` = 30**(0.511 / 0.504).
- 두 N 모두 예측 대기열 평균이 문턱 0.1보다 훨씬 크다(N24 약 7, N30 약 13) → 사전 분류는 모든 cell `queue`(대기열 영역). 대기열이 없는 영역의 cell은 이 실험에 없다.

| N | BASE lo / hi | POOL lo / hi (Δ=762) | POOL lo / hi (Δ=500) | BASE 대기열 lo |
|---|---|---|---|---|
| 10 | 0.982 / 0.983 | 0.993 / 0.994 | 0.991 / 0.992 | 0.00 |
| 11 | 0.971 / 0.971 | 0.982 / 0.982 | 0.976 / 0.977 | 0.01 |
| 12 | 0.955 / 0.955 | 0.972 / 0.973 | 0.968 / 0.969 | 0.01 |
| 13 | 0.966 / 0.966 | 0.974 / 0.974 | 0.972 / 0.972 | 0.10 |
| 14 | 0.959 / 0.958 | 0.973 / 0.973 | 0.969 / 0.970 | 0.35 |
| 15 | 0.951 / 0.951 | 0.966 / 0.967 | 0.964 / 0.964 | 0.24 |
| 16 | 0.957 / 0.958 | 0.976 / 0.976 | 0.969 / 0.968 | 1.32 |
| 17 | 0.941 / 0.938 | 0.960 / 0.962 | 0.957 / 0.955 | 0.70 |
| 18 | 0.943 / 0.943 | 0.965 / 0.964 | 0.957 / 0.960 | 1.71 |
| 19 | 0.913 / 0.919 | 0.951 / 0.947 | 0.942 / 0.942 | 1.95 |
| 20 | 0.897 / 0.898 | 0.933 / 0.935 | 0.922 / 0.920 | 2.49 |
| 21 | 0.900 / 0.897 | 0.934 / 0.934 | 0.926 / 0.928 | 4.04 |
| 22 | 0.874 / 0.876 | 0.918 / 0.916 | 0.909 / 0.911 | 3.36 |
| 23 | 0.893 / 0.895 | 0.929 / 0.929 | 0.917 / 0.919 | 4.42 |
| 24 | 0.835 / 0.836 | 0.908 / 0.911 | 0.888 / 0.891 | 7.11 |
| 25 | 0.850 / 0.851 | 0.900 / 0.898 | 0.883 / 0.886 | 6.73 |
| 26 | 0.840 / 0.836 | 0.895 / 0.896 | 0.887 / 0.882 | 7.45 |
| 27 | 0.726 / 0.718 | 0.866 / 0.858 | 0.839 / 0.828 | 9.32 |
| 28 | 0.727 / 0.707 | 0.875 / 0.878 | 0.839 / 0.845 | 9.67 |
| 29 | 0.594 / 0.569 | 0.863 / 0.867 | 0.809 / 0.796 | 11.34 |
| 30 | 0.511 / 0.504 | 0.848 / 0.837 | 0.773 / 0.776 | 13.24 |
| 31 | 0.390 / 0.398 | 0.780 / 0.783 | 0.675 / 0.677 | 13.92 |
| 32 | 0.195 / 0.184 | 0.717 / 0.688 | 0.493 / 0.479 | 16.66 |
| 33 | 0.187 / 0.178 | 0.702 / 0.696 | 0.559 / 0.549 | 17.33 |
| 34 | 0.089 / 0.079 | 0.462 / 0.449 | 0.319 / 0.322 | 18.21 |
| 35 | 0.040 / 0.039 | 0.390 / 0.359 | 0.185 / 0.183 | 19.14 |
| 36 | 0.004 / 0.009 | 0.266 / 0.266 | 0.121 / 0.114 | 21.04 |
| 37 | 0.009 / 0.003 | 0.161 / 0.171 | 0.070 / 0.078 | 22.54 |
| 38 | 0.000 / 0.000 | 0.088 / 0.081 | 0.028 / 0.022 | 23.19 |
| 39 | 0.000 / 0.000 | 0.041 / 0.036 | 0.009 / 0.010 | 23.22 |
| 40 | 0.000 / 0.000 | 0.028 / 0.022 | 0.008 / 0.006 | 24.72 |

## 4. 예측기와 참조 시간 채널 (지시문 §3.2)

- 주 예측기 `full` = GTASK25와 같음: `gpu_mt_sim` LRU + step 시간 `price + c_long·(Σ decode 문맥 − 128·decode 수)`, `c_long` = 2.1078 × 10⁻⁴ ms/token(`experiments/gpu/g10/ctx_long_result/summary.json`, L ≤ 7,000에서 측정 → 이번 최대 문맥 안, 외삽 아님). bound lo·hi. 비용 비 예측 `R_PRED` = replicate별 (구성 / BASE) **가격** 호출당 비의 중앙값(G10 C와 같은 정의), pooled 비도 함께 기록.
- `fix_ref`(작업 C): 같은 plan을 BASE로 `full` 시뮬레이션한 도착 시각(재도착과 세션 교체 첫 호출, 창 규칙 없이 전체 plan을 돌려 모든 요청의 시각을 얻음)으로 모든 후보의 도착을 고정, `fixed_arrivals_causal = True`(ARRIVAL_ABLATION_PLAN.md §2). 통합 엔진(`continuum.sim` paged, `tests/gpu_ctx_parity.py`와 같은 descriptor 구성, context_cost = c_long).
- **재현 확인(측정 전)**: 통합 엔진 `full`이 주 예측기의 요청 재사용 [hit, n], 평가 구간 호출 수, 호출당 가격을 160/160 (N × r0–r9 × 구성 × bound) **차이 0**으로 재현했고, BASE에서 `fix_ref` = `full`(160 중 BASE 40/40). 기존 parity: `tests/gpu_sim_parity.py` 44 cell 차이 0, `tests/gpu_ctx_parity.py` 0.
- **참조 채널**: DIRECT_EXEC(`--exec-timing`, GTASK23 계측). 겹침 검사 허용치는 **0.01 ms + float32 간격(s에서)**으로 이 문서에서 고정한다(GTASK24 사후 진단 1의 보정 규칙; 새 자료를 보기 전의 규칙 수정이며 G-10의 `NA` 판정은 바꾸지 않는다). G-10 원 규칙(0.01 ms)으로 본 값도 나란히 보고한다. replicate 쌍의 DIRECT 비는 두 lifecycle이 모두 DIRECT 유효(누락 0, 보정 겹침 0, 비양수 0)일 때만 쓴다. **DIRECT 유효 쌍이 cell당 3개 미만이면 그 cell의 DIRECT 판정은 `NA`이고 RECON(lo·hi 각각)으로 판정해 "공통 비용 모형 아래"라고 표시한다.** 선택 격차·이득은 N마다 네 구성이 모두 DIRECT 유효한 replicate 행이 3개 이상이면 DIRECT, 아니면 RECON lo·hi.

## 5. 동결 예측 (r0–r4, 필수 묶음의 대응 cell)

전체: `experiments/gpu/g11r/plans/PREDICTIONS_CTXGROW.json`(r0–4, r5–9, r0–9 각각; cell마다 요청 재사용, token 비율 Σhit/Σcap, `R_PRED` 중앙·pooled·replicate별, 평가 구간 호출 수와 BASE 대비 비, decode-only h, 대기열 평균(창 안 step 가중 #도착 − #admit), 영역 분류(문턱 0.1), turn별 재사용·token 비율·평균 prompt, `unified_full`·`unified_fix_ref`).

| N | 구성 | 요청 재사용 lo / hi | token 비율 lo / hi | R_PRED(중앙) lo / hi [replicate 범위 lo] | 호출 수 비 lo / hi | 대기열 평균 lo / hi | 영역 | `fix_ref` 요청 재사용 lo / hi | `fix_ref` R lo / hi | `fix_ref` 호출 수 비 lo / hi |
|---|---|---|---|---|---|---|---|---|---|---|
| 24 | BASE | 0.835 / 0.836 | 0.827 / 0.824 | 1.0000 / 1.0000 [1.000–1.000] | 1.000 / 1.000 | 7.11 / 7.21 | queue/queue | 0.835 / 0.836 | 1.0000 / 1.0000 | 1.000 / 1.000 |
| 24 | POOL | 0.888 / 0.891 | 0.883 / 0.883 | 0.9836 / 0.9679 [0.960–0.987] | 1.019 / 1.026 | 6.95 / 7.03 | queue/queue | 0.887 / 0.890 | 0.9994 / 0.9974 | 0.999 / 1.001 |
| 24 | POOL+GRID | 0.889 / 0.894 | 0.884 / 0.887 | 0.9804 / 0.9728 [0.960–0.984] | 1.020 / 1.024 | 6.97 / 7.02 | queue/queue | 0.887 / 0.890 | 0.9993 / 0.9969 | 0.999 / 1.001 |
| 24 | POOL2 | 0.921 / 0.921 | 0.914 / 0.915 | 0.9539 / 0.9508 [0.929–0.978] | 1.041 / 1.042 | 6.85 / 6.95 | queue/queue | 0.919 / 0.919 | 0.9980 / 0.9967 | 0.999 / 1.001 |
| 30 | BASE | 0.511 / 0.504 | 0.470 / 0.458 | 1.0000 / 1.0000 [1.000–1.000] | 1.000 / 1.000 | 13.24 / 13.36 | queue/queue | 0.511 / 0.504 | 1.0000 / 1.0000 | 1.000 / 1.000 |
| 30 | POOL | 0.773 / 0.776 | 0.754 / 0.756 | 0.8845 / 0.8500 [0.821–0.970] | 1.105 / 1.121 | 12.42 / 12.49 | queue/queue | 0.723 / 0.730 | 0.9962 / 0.9946 | 0.999 / 0.999 |
| 30 | POOL+GRID | 0.772 / 0.767 | 0.753 / 0.752 | 0.8725 / 0.8459 [0.828–0.970] | 1.106 / 1.116 | 12.43 / 12.53 | queue/queue | 0.724 / 0.732 | 0.9984 / 0.9945 | 0.996 / 0.999 |
| 30 | POOL2 | 0.874 / 0.879 | 0.871 / 0.870 | 0.8267 / 0.7987 [0.712–0.946] | 1.167 / 1.175 | 11.99 / 12.09 | queue/queue | 0.864 / 0.866 | 1.0043 / 1.0021 | 0.991 / 0.991 |

### 5.1 추천 구성 (지시문 §3.6 항목 6, `SELECTION_CTXGROW.json`)

규칙: 예측 비용 비(BASE 대비 pooled 호출당 가격 비의 lo/hi 평균)가 최저값의 1 % 이내(비 ≤ 최저 × 1.01)인 후보 중 pool이 가장 작은 것, pool이 같으면 기본 격자.

| N | 모형 | 비용 비 (lo/hi 평균, pooled) BASE / POOL / POOL+GRID / POOL2 | 1 % 이내 | 추천 | 허용 폭 없는 최저 |
|---|---|---|---|---|---|
| 24 | `full` | 1.0000 / 0.9723 / 0.9719 / 0.9504 | POOL2 | **POOL2** | POOL2 |
| 24 | `fix_ref` | 1.0000 / 0.9984 / 0.9981 / 0.9974 | BASE, POOL, POOL+GRID, POOL2 | **BASE** | POOL2 |
| 30 | `full` | 1.0000 / 0.8757 / 0.8775 / 0.8220 | POOL2 | **POOL2** | POOL2 |
| 30 | `fix_ref` | 1.0000 / 0.9954 / 0.9965 / 1.0032 | BASE, POOL, POOL+GRID, POOL2 | **BASE** | POOL |

- **`full`은 두 N 모두 `POOL2`를 추천한다**(1 % 이내 후보가 POOL2 하나). 지시문 §3.3이 걱정한 "가장 큰 pool이 자명하게 뽑히는" 경우가 그대로 나왔다 — 허용 폭 1 %보다 모형이 예측한 POOL2의 이득(N24 2.2 %, N30 6.1 %)이 크기 때문이다. 이 실험이 보는 것은 그 이득이 실측에서도 1 % 이상인지(선택 격차)와, POOL2가 POOL보다 실제로 나은지(이득 구간)다.
- **`fix_ref`는 두 N 모두 `BASE`를 추천한다**(모든 후보가 1 % 이내 → 가장 작은 pool). 두 모형의 추천이 다르다. 각 추천의 관측 선택 격차를 보고한다(판정 아님).

### 5.2 용량 확장 대비 예측 비 (`R_PRED` 중앙의 비)

| N | 비 | lo | hi |
|---|---|---|---|
| 24 | POOL+GRID/POOL | 0.9968 | 1.0050 |
| 24 | POOL2/POOL | 0.9698 | 0.9823 |
| 30 | POOL+GRID/POOL | 0.9865 | 0.9952 |
| 30 | POOL2/POOL | 0.9346 | 0.9396 |

### 5.3 turn별 예측 (BASE, lo; 지시문 §3.8 표 3의 예측 쪽)

| N | turn | 평균 prompt (plan r0–r4) | 예측 요청 재사용 BASE lo | 예측 token 비율 BASE lo |
|---|---|---|---|---|
| 24 | 1 | 1626 | 0.750 | 0.746 |
| 24 | 2 | 2029 | 0.862 | 0.853 |
| 24 | 3 | 2433 | 0.852 | 0.840 |
| 24 | 4 | 2843 | 0.835 | 0.816 |
| 24 | 5 | 3234 | 0.858 | 0.839 |
| 24 | 6 | 3639 | 0.822 | 0.806 |
| 24 | 7 | 4012 | 0.863 | 0.853 |
| 30 | 1 | 1603 | 0.522 | 0.488 |
| 30 | 2 | 2015 | 0.497 | 0.489 |
| 30 | 3 | 2444 | 0.550 | 0.505 |
| 30 | 4 | 2831 | 0.530 | 0.489 |
| 30 | 5 | 3246 | 0.543 | 0.491 |
| 30 | 6 | 3616 | 0.476 | 0.456 |
| 30 | 7 | 4043 | 0.429 | 0.393 |

## 6. 판정 기준 (측정 전 고정, `experiments/gpu/g11r/judge_cg.py`)

공통: 관측 재사용률 = 평가 창(`w0 ≤ sent_s < w1`, 120 s) turn ≥ 1 요청 중 `cached_tokens > 0` 비율(cell 안 replicate 합산). token 비율 = Σ cached / Σ cap(`GPU_REUSE_SUPPLEMENT.md` §1.1, `gpu_mt_measure`). 판정 대상 = 필수 묶음 8 cell(N 2 × 구성 4, r0–r4). lo·hi 각각 판정하고 PASS는 두 bound 모두에서 성립해야 한다. 최종 표기는 GPU 선등록 개정 1 §7.2 표(`PASS`, `PASS (skill NOT_INFORMATIVE)`, `NOT_CONFIRMED (base PASS, skill FAIL)`, `FAIL`). replicate가 빠진 cell이 있으면 `(INCOMPLETE)`를 붙인다.

| 항목 | 기준 |
|---|---|
| 재사용률 (요청) | 개정 1 §5.1/§7.2: (a) 8/8 cell \|예측 − 관측\| ≤ 0.10, (b) \|평균 오차\| ≤ 0.05, skill MAE ≤ 0.5 × MAE(영 0.84718), MAE(영) < 0.05이면 skill `NOT_INFORMATIVE` |
| 재사용 비율 (token) | 같은 형태. **영 예측기 = GTASK11 BASE(N 20·22·24·26) 관측 Σcached/Σcap 합산 = 7,091,984 / 10,468,912 = 0.67743**(`GPU_REUSE_SUPPLEMENT.md` §1.1, 측정 전 계산). 참고로 확증 N 20–24만이면 0.75959(판정에 쓰지 않음) |
| 비용 비 | 개정 1 §5.2/§7.3, 대상 6 cell(N 2 × POOL·POOL+GRID·POOL2). m = 참조 채널 쌍 비의 중앙값, CI = replicate bootstrap(10,000회, seed 20271250). 비교하는 R_PRED = 판정에 들어간 replicate의 `R_PRED` 중앙값(G10 C와 같음). 기본: \|R_PRED − m\| ≤ 0.03 ∧ 방향 일치(CI가 1을 포함하면 \|R_PRED − 1\| ≤ 0.03), 강화: R_PRED ∈ [l − 0.01, u + 0.01], skill Σ\|R_PRED − m\| ≤ 0.5 Σ\|1 − m\|(평균 \|1 − m\| < 0.01이면 `NOT_INFORMATIVE`). PASS ⇔ 6/6 기본 ∧ 강화 ≥ 5/6 ∧ skill. 기존 규칙(6 cell CI 모두 1 포함 → NOT_INFORMATIVE)도 병기 |
| 순위 | 개정 1 §5.3: N마다 6쌍의 짝 비 중앙값·CI. CI가 1을 포함하지 않는 쌍 중 **예측 방향이 lo·hi에서 같은 쌍**만 판정 대상. 모두 예측 순서 = 관측 순서면 PASS, 대상 0이면 `UNRESOLVED` |
| 점유 분포 h | 개정 1 §5.6/§7.4: 관측 h = step별 decode 수(decode 없는 step 제외)의 step 가중 분포(`main_judge.decode_h`). 8 cell TVD 중앙 ≤ 0.10 ∧ 최대 ≤ 0.20 ∧ skill(TVD 중앙 ≤ 0.5 × 균등 {1..8}의 TVD 중앙) |
| **선택 격차** | N마다 `추천(full) 구성의 관측 비 / 관측 최저 후보의 비 − 1`(관측 비 = 네 구성이 모두 유효한 replicate 행에서 BASE 대비 쌍 비의 중앙값). **≤ 0.01이면 PASS.** CI는 행을 함께 재표집하고 선택(추천·관측 최저)은 고정. BASE를 뺀 세 후보의 관측 비가 서로 1 % 이내면 `낮은 판별력` 표시 |
| **용량 확장 대비 이득** | N마다 `POOL+GRID/POOL`, `POOL2/POOL`(= 추천/POOL)의 쌍 비 중앙값, CI, replicate별 범위. CI 상한 < 1 → `이점 확인`, CI가 1 포함 → `동률 또는 INCONCLUSIVE`, 하한 > 1 → `손해`. 예측(lo/hi 평균)이 CI 안에 드는지 |
| 부하 영역 분류 | 예측 분류 = 관측 분류(관측 대기열 평균, 창 안 `[GSTEP]` wall마다 송신했으나 LOOKUP 전인 요청 수, GTASK14 정의, 문턱 0.1)인 cell 수 보고. 판정 아님 |
| preemption | 모든 lifecycle에서 0. 1건이라도 있으면 그 lifecycle은 INVALID(재실행하지 않음)이고 판정에서 빠진다. 설계상 불가(§2)이므로 관측되면 설계 오류로 보고한다 |

- "관측 최저"는 5 replicate의 최저이며 참 최적의 증명이 아니다.

### 6.1 작업 C 판정 (지시문 §5.5)

- 대상 = BASE가 아닌 6 cell. 지표 (a) 평가 구간 호출 수의 BASE 대비 비(관측 = cell 합산 호출 수 / 같은 N BASE 합산, 로그에서 직접 세므로 비용 모형과 무관 — **주 지표**), (b) 요청 단위 재사용률. 각 모형의 lo·hi 평균 예측의 절대 오차 합.
- (a)·(b) 모두 `full`의 합 ≤ 0.5 × `fix_ref`의 합 → `완료 기반 계산 필요`; 하나만 → `부분`; 둘 다 아님 → `구별되지 않음`. 관측 호출 수 비가 6 cell 모두 [0.97, 1.03]이면 (a)는 `NOT_INFORMATIVE`, (b)만으로 판정.
- 추천 구성이 두 모형에서 다른지(이번 예측에서는 두 N 모두 다르다: `full` POOL2, `fix_ref` BASE)와 각 추천의 관측 선택 격차를 보고한다(판정 아님).

## 7. 측정

- **필수 묶음**: 4 후보 × N 2 × r0–r4 = **40 lifecycle**(같은 plan을 네 후보가 공유). **추가 묶음**: 추천(`POOL2`), `POOL`, `BASE`의 r5–r9, **두 N 모두**(+30). 추가 묶음은 필수 묶음의 판정 commit 뒤에 시작한다. 추가 묶음은 선택 격차(추천 대 POOL·BASE 중 관측 최저)와 용량 확장 대비 이득(`POOL2/POOL`)을 10쌍으로 **보고**하기 위한 것이며 필수 묶음의 판정을 바꾸지 않는다(`judge_cg.py --bundle extra`는 추가 묶음 구성 {BASE, POOL, POOL2}의 r0–r9 행으로 같은 지표를 다시 계산한다. 이때 선택 격차의 후보는 그 세 구성이고, POOL+GRID 값은 r0–r4 그대로다).
- 순서 `plans/ORDER_CG.json`(`make_order_cg.py`, seed 20271260): round r마다 두 N 블록 순서를 섞고 블록 안 후보 순서를 무작위 순열로.
- runner·창·서버 재기동·관측은 G-10 C와 같다(`gpu_mt_runner.py --stream --exec-timing`, 평가 120 s, card `GPU-4485e769…`). observation patch(`[GSTEP]`·`[GPFX]`)와 exec 층(`[GEXEC]`)은 설치본에 적용된 상태 그대로다(새 patch 없음).
- driver `run_cg.sh`(`setsid nohup`, 세션과 분리): 순서대로 실행 → INVALID(preemption 없음) 또는 유효하지만 DIRECT 불완전·보정 겹침 있음인 lifecycle을 순서표 뒤에 **1회** 재실행(`.retry1`; preemption이 있는 lifecycle은 재실행하지 않음) → `judge_cg.py` 1회 → `experiments/gpu/g11r/result/verdict_<bundle>.json`만 local commit → `git push origin gpu-a6000`(사용자 허락 시, force 없음). 두 번째도 INVALID면 그 replicate는 빠지고 남은 수로 판정한다.
- 예상 소요: lifecycle당 약 3.5–4 분(G-10 C 기준) → 필수 약 2.5–2.7 h, 추가 약 1.8–2 h.
- 12/08 밤(KST)까지 필수 묶음이 다 끝나지 않으면 replicate 수가 채워진 cell만 판정하고 나머지는 `INCOMPLETE`로 보고한다.

## 8. 사전 예측 (기록용, 판정 아님)

- 요청 재사용: G-10 C(고정 512)에서 주 예측기가 0.025–0.054 과대였다. 이번 평균 segment는 약 266으로 그 사이 크기라 과대 0.01–0.04를 예상한다. N24 cell은 (a)(b) 통과 쪽, N30 BASE(붕괴 경사 중간, 0.51)는 GTASK11 N26처럼 동역학 오차가 커질 수 있어 단일 cell 0.10 초과 위험이 있다. skill은 영 0.847이 N30 cell에서 크게 틀리므로 통과 쪽.
- token 비율: 요청 단위와 같은 방향, 오차는 조금 더 크다(작업 B에서 LONG의 token 오차가 문맥과 함께 커졌다).
- 비용 비: N30은 예측 효과가 크다(POOL 0.85–0.88, POOL2 0.80–0.83). G-10 C·GTASK24에서 DIRECT 비가 가격 비보다 1에 가깝게 나온 경향이 있어 N30에서 기본 기준(0.03) 초과 cell이 나올 수 있다 → 비용 비 `FAIL` 쪽 위험. N24는 효과 2–5 %라 통과 쪽.
- 선택 격차: N30은 POOL2의 예측 이점이 커서 관측 최저도 POOL2일 것 → PASS 쪽. N24는 POOL2 대 POOL 차가 2–3 %라 PASS 쪽이지만 `낮은 판별력` 가능.
- 이득: `POOL2/POOL`은 N30에서 `이점 확인`, `POOL+GRID/POOL`은 두 N 모두 `동률 또는 INCONCLUSIVE`.
- 작업 C: `full`은 N30에서 호출 수 비 1.10–1.17을, `fix_ref`는 ≈ 1을 예측한다. 관측 호출 수 비는 1보다 클 것(작업 B: GTASK24 KV/BASE 1.12) → (a)는 `full` 우세. (b)는 N30 POOL·POOL+GRID에서 두 모형이 0.05 갈린다(0.77 대 0.72) → `완료 기반 계산 필요` 또는 `부분`.

## 9. 파일과 SHA256 (이 commit)

| 파일 | SHA256 |
|---|---|
| `experiments/gpu/g11r/cg_plan.py` | `6c1af6cd16b84a16f5a558c9c8b1ab6c624203bb29ce1aea634d8b3c196af77a` |
| `experiments/gpu/g11r/predict_cg.py` | `9e9b91eca5bf7e9b5e3d1651c943f58f7e71e2414ac89fdb410c03e6807c9d3b` |
| `experiments/gpu/g11r/judge_cg.py` | `b53ef9bb3fd0d661b8e00b4246c5ce4f907654b67fe10aa586fd1ae339817c6b` |
| `experiments/gpu/g11r/run_cg.sh` | `076e21283e5b1eaa848b4ada08a31bfc7637400395b3f63e607091a248b9be5c` |
| `experiments/gpu/g11r/make_order_cg.py` | `1d34ac09979de09a4eb6da26c41fdc05913faf86773e867491c908de09a0a6eb` |
| `experiments/gpu/g11r/plans/CONFIGS.json` | `192fad7f25ea7aa9e72fcb5e77212a4c904af7544ad313561ac16836afd5dd8d` |
| `experiments/gpu/g11r/plans/INDEX.json` | `504c8f5aae4c68d18e2f8e4543718b1231bdba89053b8ab94948c2cc12cf8bfa` |
| `experiments/gpu/g11r/plans/ORDER_CG.json` | `ca8c9bf1bbf70de02e75de7f5795b8339e824c713b12fdfe804db4d081c73bee` |
| `experiments/gpu/g11r/plans/PREDICTIONS_CTXGROW.json` | `1f7b82779d4d18f7245fd1ff8842b695349ef65c674609b487e49830ba4e5e79` |
| `experiments/gpu/g11r/plans/SELECTION_CTXGROW.json` | `f5bc641f6fbff542805e0785445c737799ac6ca840e8b008ef2545c5e65d1f81` |
| `experiments/gpu/g11r/pred_log/PREDICT_LOG.json` | `1c9f7906cd56a750a9f66ec62ae0f12f3418c89ab4b8eec701426a32a78735bc` |
| `experiments/gpu/multiturn/configs.py` | `76a10ed3f5c2eefce4358543d0724e9792bb6b1ac8fbee4768b9c2edc06f803e` |
| plan 20개 `plans/g11r-cg-n{24,30}-r{0..9}.json`(이름순으로 이어 붙인 byte) | `542eeaea438525b14c962d88d362c11f9d6618d051bfecfd34f27c4083a9e251` (파일별은 `INDEX.json`) |

## 10. 사실 기록

- 측정 전 개정 2건(§3): scan 범위 확장, `cycle_s` 기준 구성 고정. 둘 다 CTXGROW 측정 자료를 보기 전이다.
- 판정 script 점검: G-10 C의 N24 LONG lifecycle(이미 커밋된 판정의 자료)을 가짜 tag로 엮어 코드 경로만 시험했다. 이 시험에서 h TVD 계산의 key 형식 버그(예측 JSON의 문자열 key 대 관측 int key)를 찾아 고쳤고, 자료가 없는 cell의 비용 항목을 만들지 않도록 고쳤다. CTXGROW 자료는 이 시험에 없다. 같은 점검에서 추가 묶음 모드가 네 구성 모두 있는 행만 쓰도록 짜여 r5–r9가 선택 격차에서 빠지는 문제를 찾아, 추가 묶음 구성 집합으로 계산하도록 고쳤다.
- GPU 점유: 이 문서 작성 시점에 이 저장소와 무관한 `train_lora_b1.py`가 GPU 0·1을 쓰고 있다([G11_STATUS.md](G11_STATUS.md)). 측정은 GPU가 빈 뒤에만 시작한다.
