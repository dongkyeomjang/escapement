# G-11 작업 C (선택) — 수정 시간 모형의 새 확증 선등록

작성: 2026-10-09. GPU 지시문 G-11 §5. 기록 TASK는 [GTASK29](GTASK29.md)다. **이 문서, plan, 두 예측기의 동결 예측, 순서표, 판정 script, driver, manifest를 측정 전에 commit한다.**

## 1. 실시 근거와 성격

- D([GTASK28](GTASK28.md), 선등록 [G11_D_PREREG.md](G11_D_PREREG.md))의 C 관문 4조건이 모두 충족됐다(`d_result/analysis.json` `C_gate.adoptable = true`).
  - H_L `SUPPORTED`(9/9 그룹)
  - mixed cell 전부 도달
  - γ_d 비 1.12
  - M1 holdout mixed 상대 잔차 최대 0.025
- 시간: B N25 종료(약 13:40 UTC) 뒤 40 lifecycle × 236 s(G-10 C p90) × 1.2 + 판정이면 약 17:00 UTC에 끝나, 2026-10-10 03:59 UTC보다 이르다.
- 이 검증은 **GTASK25를 써서 원인을 찾은 뒤 새 표본에서 검증하는 모형 개정**이다. GTASK25의 사전 예측이 성공한 것으로 고치지 않는다. GTASK25의 C1 hi FAIL과 C2 lo FAIL은 그대로다.
- 새 예측기는 GPU 파일 영역 안의 GPU 전용 실험 경로다(`g11/gpu_mt_sim_qL.py`). accelerator-neutral descriptor(`src/continuum/`)는 바꾸지 않는다. 통합이 필요하면 NPU 워커 소관으로 남긴다.

## 2. plan·구성 (G-10 C와 같은 법칙)

- N = 24, r = 0..9, seed `20265200 + r`. G-11 범위는 미사용으로 확인됐다([G11_B_PREREG.md](G11_B_PREREG.md) §2). D(20265400대)와 B(20265100대)와도 겹치지 않는다.
- SHORT_TOOL은 이후 segment 8 token, LONG_TOOL은 512 token이다. 같은 plan_id·seed를 써서 세션별 첫 prompt·생성 길이·대기·text seed가 같다(`predict_c11.py`가 assert). `cycle_s`는 LONG plan의 해석 GPU_LONG_KV lo 값을 쓴다.
- pool: GPU_LONG_BASE 3,617 / GPU_LONG_KV 4,379(G-10 C 값, `g10/plans_c/CONFIGS.json`). 새 plan의 preemption 필요 block은 최대 3,401 ≤ 3,617이므로 active preemption 구조적 불가가 유지된다. 비용 효과를 위해 pool을 바꾸지 않는다.
- 행렬: 2 도구 조건 × 2 pool × 10 paired replicate = **40 lifecycle**. 순서 `g11/plans_c/ORDER_C11.json`(seed 20265260, SHA256 `0f4f2b8ccc645494…`): replicate 순서를 섞고, replicate 안 4 cell은 서로 다른 순열 10개다. runner·창·재기동·관측은 B와 같다(`--stream --exec-timing`).

## 3. 두 예측기 (둘 다 동결, `plans_c/PREDICTIONS_C11.json` SHA256 `d2bf34e9687ddf95…`)

| 예측기 | 시뮬레이터 | step 시간(사건 진행 입력) |
|---|---|---|
| current | `multiturn/gpu_mt_sim.py`(무수정) | `price + c_long·(decode ctx − 128·d)`(G-10 C 형태), c_long = 2.1078 × 10⁻⁴ ms/token |
| qL(새 시간 모형) | `g11/gpu_mt_sim_qL.py`(위 파일의 복사본. step_cost에 `prefill_qL` = Σ(chunk token × chunk 앞 KV 문맥)만 추가) | current + **γ·prefill_qL**, γ = 6.6183 × 10⁻⁶ ms/token²(D M1, lifecycle 0·1 적합) |

- 회귀 확인: qL 시뮬레이터에 γ = 0을 넣으면 current와 재사용·가격·sim 시간이 정확히 같다(`predict_c11.py`가 assert).
- **가격 함수와 비용 정의(창 안 시뮬레이션 step의 가격 합 / 창 요청 수)는 바꾸지 않는다.** 바뀌는 것은 사건 진행 시간 입력뿐이다. 직접 비용(DIRECT)을 예측한다고 주장하지 않는다.
- lo / hi는 두 가격 설정이며 통계적 신뢰구간이 아니다. **주 예측 bound는 lo**로 측정 전에 정한다(GTASK19 이후 표의 관례). hi도 판정하고 함께 보고한다.

| 예측기 | 도구 | bound | 재사용 BASE / KV (요청/token) | R_PRED |
|---|---|---|---|---|
| current | SHORT | lo | 0.948/0.946 · 0.962/0.961 | 0.9939 |
| current | SHORT | hi | 0.944/0.942 · 0.963/0.963 | 0.9881 |
| current | LONG | lo | 0.442/0.394 · 0.808/0.781 | 0.8048 |
| current | LONG | hi | 0.414/0.353 · 0.803/0.781 | 0.7857 |
| qL | SHORT | lo | 0.946/0.945 · 0.961/0.961 | 0.9969 |
| qL | SHORT | hi | 0.946/0.943 · 0.964/0.963 | 0.9951 |
| qL | LONG | lo | 0.403/0.355 · 0.797/0.775 | 0.7989 |
| qL | LONG | hi | 0.374/0.318 · 0.792/0.770 | 0.7978 |

## 4. 관측·채널

- 재사용률 = 창 요청 중 turn ≥ 1이고 `cached_tokens > 0`인 비율(cell pooled).
- token 재사용률 = Σ cached / Σ reusable([G10_C_PREREG.md](G10_C_PREREG.md) §6과 같은 정의).
- 비용 비 참조 채널은 **DIRECT_EXEC로 고정**한다. 유효성은 G-11 검사([GTASK26](GTASK26.md))다. RECON lo/hi는 보고만 한다.
- 판정 replicate = 두 pool 모두 유효, preemption 0, DIRECT 유효. bootstrap은 replicate 단위로 하며 seed는 20265250이다.
- INVALID·DIRECT 검사 결함·preemption 처리: [G11_B_PREREG.md](G11_B_PREREG.md) §3과 같다(driver `run_c11.sh` = `run_b11.sh`와 같은 규칙). preemption이 관측되면 C 확증을 범위 위반으로 중단하고 원인을 보고한다.

## 5. 판정 기준 (G-10 C §6 그대로, 예측기마다, bound마다)

| 항목 | 기준 |
|---|---|
| C1 요청 재사용 | 4 cell 모두 \|예측 − 관측\| ≤ 0.05 |
| C2 token 재사용 | 4 cell 모두 ≤ 0.05 |
| C3 재사용 skill | Σ\|오차\| ≤ 0.5 × Σ\|0.84718 − 관측\|. token skill은 사전 기준선이 없어 `NA` |
| C4 비용 비 | 도구 조건마다 \|median R_PRED − median R_DIRECT\| ≤ 0.03 |
| C5 비용 skill | Σ_조건 \|R_PRED − R_DIRECT\| ≤ 0.5 × Σ\|1 − R_DIRECT\|. 기준선 합 ≤ 1e-12이면 `NA` |

- **새 시간 모형(qL) 채택 규칙**: 주 bound(lo)에서 qL이 C1–C5(C3 token skill `NA` 제외)를 모두 통과하고, **같은 새 관측에서** qL의 요청 재사용 MAE와 최대 \|오차\|가 둘 다 current보다 작아야 한다. 특정 실패 cell을 빼거나 문턱을 바꾸지 않는다.
- 보고(판정 없음): 셀별 오차, MAE, 최대 오차(두 예측기 × 두 bound), partial 비율, 실제 prefill 계산 token, 문맥 분위수, truncation, 대기 proxy 대 예측, 절대 호출당 시간, R_DIRECT CI·sign test.

## 6. 사전 예측 (기록용)

- 재사용: qL은 LONG/BASE를 current보다 0.04 낮게 예측한다. GTASK25의 과대 예측(+0.05)이 같은 크기로 이 seed에서도 나타나면 qL의 오차가 더 작다. C1·C2는 qL이 통과 쪽, current는 LONG/BASE에서 문턱 근처다.
- 비용 비: 두 예측기 모두 LONG R_PRED가 0.80 근처다. GTASK25 사후 DIRECT 비(0.877, 다른 seed)를 보면 DIRECT는 1에 더 가까울 가능성이 크다 → **C4 LONG이 두 예측기 모두 FAIL 쪽**이고, 그러면 qL 채택도 안 된다. 이것은 가격 기반 비가 context 비용(DIRECT에 공통으로 더해짐)을 포함하지 않는다는 B의 결과(RECON − DIRECT −0.014)와 같은 방향이며, 긴 문맥에서는 더 클 것이다.
