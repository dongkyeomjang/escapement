# G-11 작업 B — 기존 비용 모형의 새 독립 시간 확증 (새 seed) 선등록

작성: 2026-10-09. GPU 지시문 G-11 §3. 기록 TASK는 [GTASK27](GTASK27.md)다. **이 문서, plan, 동결 예측, 순서표, 검사 규칙, 판정 script, driver, manifest를 측정 전에 commit한다.** 작업 A(검사 교정, [GTASK26](GTASK26.md))는 끝났다. 새 seed는 A의 결과를 보기 전에 정한 범위에서 골랐다.

## 1. 성격

- 이미 본 N(28·25)에서 **새 seed로 직접 시간을 검증하는 실험**이다. 미사용 동시성에 대한 blind가 아니다. 태그는 `new_confirmatory`.
- G-10 B([GTASK24](GTASK24.md))의 선등록 판정 `NA`와 사후 진단(R_DIRECT N28 0.8957, N25 0.8751)은 그대로 남는다. 사후 값은 이번 목표값이 아니다. 이번 확증이 실패하면 실패를 그대로 남긴다.

## 2. seed·plan·예측 (동결)

- seed 범위 20265000–20265999를 G-11에 배정했다. `origin/main`(`9222d72`)과 `gpu-a6000`(`d650610`)의 모든 plan `base_seed`와 script·문서의 seed 상수에서 이 범위가 쓰이지 않았음을 확인했다(G10 = 20264xxx).
- plan `experiments/gpu/g11/plans_b/g11b-n{N}-r{r}.json`, N = 28(필수)·25(선택), r = 0..9, seed `20265100 + 10k + r`(k = 0: N28, 1: N25). 생성 법칙은 G-10 B와 같다(첫 prompt U(800, 1600), 이후 segment 8, 생성 U(32, 256), 8 turn, toolmix gap 상한 60 s, `cycle_s` = 해석 GPU_KV 예측). active preemption 구조적 불가 상한: plan별 필요 block 1,537–1,665 < 1,900.
- 예측기: `g11/predict_b11.py` = `g10/predict_b.py`의 복사본이다. seed 블록, plan 이름, 출력 경로만 다르다. 시뮬레이터는 `gpu_mt_sim` LRU + `StepCost("ctx")`(GTASK18 c = 2.120 × 10⁻⁴ ms/token), 가격 `gpu_cost` lo/hi다. GTASK24 DIRECT나 GTASK25 LONG mixed 오차로 보정하지 않는다.
- 동결 예측 `g11/plans_b/PREDICTIONS_B11.json`(SHA256 `7971d6b4b2c0c12e…`), plan 목록 `INDEX.json`(`0d5b1f59873ed351…`):

| N | bound | median R_PRED | replicate별 R_PRED | 재사용 BASE / KV |
|---|---|---|---|---|
| 28 | lo | 0.8744 | 0.888 0.929 0.840 0.839 0.866 0.943 0.874 0.854 0.914 0.875 | 0.278 / 0.664 |
| 28 | hi | 0.8708 | 0.891 0.921 0.842 0.832 0.866 0.941 0.872 0.856 0.921 0.870 | 0.275 / 0.652 |
| 25 | lo | 0.9538 | 0.883 0.952 0.924 0.957 0.950 0.960 0.972 0.972 0.955 0.890 | 0.701 / 0.859 |
| 25 | hi | 0.9464 | 0.873 0.936 0.883 0.942 0.951 0.954 0.973 0.953 0.961 0.866 | 0.693 / 0.856 |

- lo / hi는 두 가격 설정이며 통계적 신뢰구간이 아니다. 두 bound 모두 판정한다.

## 3. 구성·순서·실행

- GPU_BASE 1,900 / GPU_KV 2,300 block, `max_num_seqs` 8, budget 2,048, 격자 (1,2,4,8,16). 모델·정밀도·device UUID(`GPU-4485e769…`)·server 인자는 G-10 B와 같다. 관측 patch + exec 층(`model_runner.py` `60bcc2a5…`, 변경 없음).
- runner `gpu_mt_runner.py --stream --exec-timing`, 120 s 평가창, 기존 warm-up, lifecycle마다 서버 재기동.
- 순서 `g11/plans_b/ORDER_B11.json`(seed 20265160, SHA256 `dfa56b092259a000…`): N28 블록 다음에 N25 블록. replicate 순서는 고정 shuffle이고, 블록마다 BASE 먼저 5쌍, KV 먼저 5쌍이다.
- driver `g11/run_b11.sh <run dir> <required|optional>`:
  - 각 lifecycle 직후 G-11 검사로 분류한다.
  - preemption > 0: 재실행하지 않고 모형 범위 위반 결과로 보존한다. 그 N의 판정은 `SCOPE_VIOLATION`이다.
  - INVALID(실행 결함: HTTP 오류, 생성 길이 불일치, 창 규칙, 외부 GPU process 등): 블록을 다 돈 뒤 같은 plan으로 1회 재실행한다.
  - 유효하지만 DIRECT가 G-11 검사에 걸림: 같은 plan으로 **즉시 1회 독립 재현**한다. 재현도 걸리면 계통 결함으로 보고 **블록을 멈춘다(`BLOCKED`)**. 남은 lifecycle을 자동으로 전부 재측정하지 않는다.
  - 블록 끝에 `judge_b11.py`를 1회 실행하고 `g11/b_result/verdict_<block>.json`만 local commit한다.
- 측정 중 script·judge를 고치지 않는다. 고쳐야 하면 행렬을 멈추고 보존한 뒤 새 개발 단계로 기록한다.
- **N25(선택) 시작 규칙(시간만으로 결정)**: N28 블록이 끝난 시각 + 20 × 244 s(G-10 B lifecycle p90) × 1.2 + 15 분(판정)이 2026-10-10 03:59 UTC(KST 12:59) 이전이면 시작한다. 작업 D와 함께 둘 다 그 시각 안에 끝날 때만 둘 다 한다. 결과의 좋고 나쁨으로 정하지 않는다.

## 4. DIRECT 채널과 검사 (작업 A 결과 반영)

- DIRECT_EXEC(step) = `prep + run` = 발행 stream의 e0→e2 구간이다. step 안 host launch 대기와 stream idle을 포함하고, step 사이 시간과 copy stream D2H는 제외한다. SM busy·HW_ACTIVE가 아니다(`NA`).
- DIRECT 유효(lifecycle) = window step 전체에 대해 `g11/exec_check.py`의 `direct_valid`이고, 다음이 모두 0이다.
  - `[GSTEP]`↔`[GEXEC]` 1:1 join 오류: 누락, `t`·`seq` 중복, 역순, 비유한값, 해석 불가
  - 비양수 prep·run
  - 겹침 위반 `gap > tau`. `tau = 0.01 + 0.5(ulp32(s_prev) + ulp32(s_cur) + ulp32(prep_prev) + ulp32(run_prev))`
  - 그리고 DIRECT 합 ≤ device 범위 + slack(유도: [GTASK26](GTASK26.md))
- 누락 DIRECT를 가격 함수로 채우지 않는다. 경계 보조에 필요한 record가 없으면 그 보조 채널은 `NA`다.

## 5. 모집단·집계

[G10_B_PREREG.md](G10_B_PREREG.md) §4와 같다.
- 창 요청: [w0, w0 + 120 s).
- window step: 첫 창 요청의 ALLOC부터 마지막 창 요청의 ALLOC까지. 혼합 step은 한 번만 센다.
- RECON_b: `gpu_cost` 가격 합 / 요청 수
- DIRECT: (prep + run) 합 / 요청 수
- `R_ch,i = 비용(GPU_KV, i) / 비용(GPU_BASE, i)`의 median
- 판정 replicate = 두 구성 모두 유효, preemption 0, DIRECT 유효
- bootstrap은 replicate 단위로 한다(요청·step을 표본으로 쓰지 않는다). nominal 95 %, 10,000회, seed **20265150**. 양측 정확 sign test.

## 6. 판정 기준 (G-10 B §5 그대로)

| 항목 | 기준 |
|---|---|
| 1 재구성 일치 | 각 N, lo·hi 모두 \|median R_RECON_b − median R_DIRECT\| ≤ 0.03 |
| 2 예측 일치 | 각 N, lo·hi 모두 \|median R_PRED_b − median R_DIRECT\| ≤ 0.03 |
| 3 예측 skill | b마다 Σ_N \|R_PRED_b − R_DIRECT\| ≤ 0.5 × Σ_N \|1 − R_DIRECT\|. 기준선 합 ≤ 1e-12이면 `NA`. 필수(`required` = N28)와 선택 포함(`all_B` = N28 + N25)을 따로 낸다 |
| 4 감소 | R_DIRECT bootstrap CI 상한 < 1이면 `CONFIRMED`, 1을 포함하면 `INCONCLUSIVE`(방향·p 값 함께), 하한 > 1이면 `INCREASE` |

- 보고(판정 없음): 세 채널의 절대 s/turn(RECON lo/hi, DIRECT, prep/run, PRED lo/hi), step 종류별 개수·DIRECT·가격, 재사용률·token 재사용률·h TVD·대기 proxy 대 예측, G-11 검사 수치(tau 위반, 기존 0.01 ms 기준 수, 최대 gap/tau).
- 보조: Appendix G 경계 보정을 모든 관측 채널과 PRED에 같은 규칙으로 적용한다. 주 결과를 보조로 대체하지 않는다.
- 검사 결함(`BLOCKED`), 실행 결함(`INVALID`), 예측 FAIL을 구분해 보고한다.

## 7. 사전 예측 (기록용, 판정 아님)

- N28: G-10 사후 진단에서 DIRECT 비가 RECON 비보다 1에 0.014–0.021 가까웠다. 이번 PRED median 0.874 / 0.871에 대해 DIRECT는 0.885–0.90, 차 0.01–0.03 → 기준 2는 통과 쪽이지만 hi는 문턱 근처다. 기준 1도 같은 이유로 문턱 근처(0.01–0.025)다.
- N25: 새 seed는 BASE 재사용이 0.70으로 붕괴가 약하다(R_PRED 0.954 / 0.946). DIRECT 비는 0.96–0.97, 기준선 \|1 − R\|이 작아 `all_B` skill은 N28에 좌우된다.
- 감소: N28 `CONFIRMED`. N25는 효과가 작아 CI 상한이 1에 가깝지만 `CONFIRMED` 쪽이다.
- DIRECT 절대값은 RECON보다 15–25 % 크다.
- G-11 검사: tau 위반 0, 기존 0.01 ms 기준으로는 lifecycle마다 수십 건이 걸린다.
