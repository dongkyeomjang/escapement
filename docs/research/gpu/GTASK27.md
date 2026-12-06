# GTASK27 — 기존 비용 모형의 새 독립 시간 확증, 새 seed (G-11 작업 B)

## 상태

DONE — 선등록 판정(태그 `new_confirmatory`):
- N28(필수): 기준 2 **FAIL**(PRED − DIRECT −0.033 / −0.037). 기준 1·3·4는 PASS / CONFIRMED.
- N25(선택): 모든 기준 PASS / CONFIRMED.
- `all_B` 기준 2는 N28 때문에 FAIL.

G-10 B의 선등록 `NA`와 사후 진단은 그대로 남는다.

## 날짜

2026-10-09

## 목적

GPU 지시문 G-11 §3. 이미 본 N(28·25)에서 새 seed로 포화 구간 비용 비 R = 비용(GPU_KV) / 비용(GPU_BASE)을 세 채널(PRED lo/hi, RECON lo/hi, DIRECT_EXEC)로 다시 측정하고, G-10 B 기준으로 판정한다. G-10의 사후 R_DIRECT(0.8957·0.8751)는 목표값이 아니다.

## 배경

- [GTASK24](GTASK24.md): 겹침 검사 결함으로 선등록 `NA`였다.
- [GTASK26](GTASK26.md): 검사를 교정했다(tau 규칙). 120 lifecycle 감사와 290 s smoke에서 위반 0이었다.
- 선등록 [G11_B_PREREG.md](G11_B_PREREG.md)

## 시작 상태

- HEAD `5961de1`(GTASK26). 선등록 commit `d4b5514`. exec 층 `60bcc2a5…` 그대로.

## 수행 내용

1. 새 seed plan 20개(seed 20265100 + 10k + r)를 만들고, `g10/predict_b.py` 복사본(`predict_b11.py`, seed·이름만 다름)으로 동결 예측을 계산했다.
2. 순서·판정(`judge_b11.py` = `judge_b.py` + G-11 검사)·driver(`run_b11.sh`: lifecycle마다 검사, DIRECT 결함이면 즉시 1회 재현 후 재현되면 중단)·manifest를 측정 전에 commit했다(`d4b5514`, 10:35:37 UTC).
3. N28 블록: 10:35:40–11:52:12, 20/20 OK, 재측정 0, 중단 0. 판정 자동 commit `230c3cf`.
4. N25 블록(시간 규칙 충족, D 뒤): 12:04:58–13:16:03, 20/20 OK. 판정 자동 commit `0223699`(N28과 N25를 함께 판정).

## 변경된 파일

- 선등록 `d4b5514`: `docs/research/gpu/G11_B_PREREG.md`, `experiments/gpu/g11/{predict_b11.py, make_b11_order.py, judge_b11.py, run_b11.sh, make_manifest.py}`, `plans_b/*`(plan 20, `PREDICTIONS_B11.json`, `ORDER_B11.json`, `INDEX.json`, `MANIFEST_B11.json`)
- 자동 commit: `experiments/gpu/g11/b_result/verdict_required.json`(`230c3cf`), `verdict_optional.json`(`0223699`)
- 기록 commit: `docs/research/gpu/GTASK27.md`, `GPU_INDEX.md`, `GPU_RESULTS_SUMMARY.md`, 사후 진단 산출물

## 실험 또는 검증 방법

- 구성: GPU_BASE 1,900 / GPU_KV 2,300 block, 격자 (1,2,4,8,16), `max_num_seqs` 8, budget 2,048. runner `--stream --exec-timing`, 120 s 창, lifecycle마다 재기동.
- 순서 seed 20265160(블록마다 BASE 먼저 5쌍, KV 먼저 5쌍), bootstrap seed 20265150
- DIRECT 유효: G-11 검사(1:1 join, 누락·중복·역순·비유한·비양수 0, gap > tau 0, 범위)
- Population: N마다 10 paired replicate(40 lifecycle), 창 요청 lifecycle당 약 270–380개
- Unit: 호출당 비용 비 replicate별 R의 중앙값, replicate 단위 bootstrap 95 % CI, 정확 sign test
- Source: `[GSTEP]`·`[GPFX]`·`[GEXEC]`, client `cached_tokens`. Device: A6000 `4485e769…`

## 결과

### 유효성·검사

| | N28 | N25 |
|---|---|---|
| lifecycle 유효 / preemption / 재측정 / 중단 | 20/20 / 0 / 0 / 0 | 20/20 / 0 / 0 / 0 |
| G-11 tau 위반 (기존 0.01 ms 기준) | 0 (989) | 0 (839) |
| 최대 gap / tau, 최대 s | 0.554, 207,382 ms | 0.558, 208,980 ms |
| join 오류·비양수·범위 실패 | 0 | 0 |

### 판정 (선등록, `verdict_optional.json`이 두 N을 함께 담음)

| 항목 | N28 (필수) | N25 (선택) |
|---|---|---|
| median R_DIRECT | 0.9075 | 0.9490 |
| median R_RECON lo / hi | 0.8936 / 0.8900 | 0.9437 / 0.9411 |
| median R_PRED lo / hi | 0.8744 / 0.8708 | 0.9538 / 0.9464 |
| 1 RECON − DIRECT (≤ 0.03) | −0.014 / −0.017 **PASS** | −0.005 / −0.008 **PASS** |
| 2 PRED − DIRECT (≤ 0.03, lo·hi 둘 다) | **−0.033 / −0.037 FAIL** | +0.005 / −0.003 **PASS** |
| 4 감소 CI | [0.880, 0.930] **CONFIRMED** | [0.910, 0.963] **CONFIRMED** |
| sign test | 10/0, p = 0.002 | 10/0, p = 0.002 |

- 3 skill(lo / hi): `required` Σ 0.033 / 0.037 ≤ 0.5 × 0.092 → PASS. `all_B` Σ 0.038 / 0.039 ≤ 0.5 × 0.143 → PASS.
- 종합: `required` = recon PASS, pred **FAIL**, skill PASS. `all_B` = recon PASS, pred **FAIL**(N28), skill PASS.

replicate별 R(N28; DIRECT, RECON lo, PRED lo, PRED hi):

| r | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
|---|---|---|---|---|---|---|---|---|---|---|
| DIRECT | 0.935 | 0.930 | 0.881 | 0.864 | 0.917 | 0.952 | 0.898 | 0.879 | 0.926 | 0.881 |
| RECON lo | 0.927 | 0.923 | 0.870 | 0.848 | 0.904 | 0.947 | 0.883 | 0.866 | 0.920 | 0.864 |
| PRED lo | 0.888 | 0.929 | 0.840 | 0.839 | 0.866 | 0.943 | 0.874 | 0.854 | 0.914 | 0.875 |
| PRED hi | 0.891 | 0.921 | 0.842 | 0.832 | 0.866 | 0.941 | 0.872 | 0.856 | 0.921 | 0.870 |

N25: DIRECT 0.888 0.963 0.910 0.954 0.948 0.943 0.984 0.950 0.964 0.888 / PRED lo 0.883 0.952 0.924 0.957 0.950 0.960 0.972 0.972 0.955 0.890

### 절대 호출당 시간 (s, 유효 replicate 중앙)

| N / 구성 | RECON lo | RECON hi | DIRECT | DIRECT prep | PRED lo | PRED hi |
|---|---|---|---|---|---|---|
| 28 BASE | 0.3426 | 0.3481 | 0.4045 | 0.0004 | 0.3398 | 0.3465 |
| 28 KV | 0.3001 | 0.3036 | 0.3617 | 0.0004 | 0.2937 | 0.2964 |
| 25 BASE | 0.2934 | 0.2962 | 0.3550 | 0.0004 | 0.2923 | 0.2962 |
| 25 KV | 0.2751 | 0.2768 | 0.3332 | 0.0004 | 0.2739 | 0.2756 |

step 종류별 (10 replicate 합, ms/step, DIRECT / 가격 lo):

| | BASE decode | BASE mixed | KV decode | KV mixed |
|---|---|---|---|---|
| N28 | 16.56 / 13.62 (50,549) | 106.2 / 94.0 (3,459) | 16.56 / 13.62 (55,930) | 76.9 / 66.2 (3,560) |
| N25 | 16.52 / 13.62 (57,313) | 69.3 / 59.2 (3,524) | 16.51 / 13.62 (61,234) | 49.5 / 40.6 (3,602) |

### 재사용·대기 (보고)

| cell | 요청 재사용 관측 / 예측 lo / hi | token 관측 / 예측 lo | h TVD lo | 대기 관측 proxy / 예측 lo (s) |
|---|---|---|---|---|
| N28 BASE | 0.268 / 0.278 / 0.275 | 0.237 / 0.243 | 0.051 | 4.36 / 4.07 |
| N28 KV | 0.613 / 0.664 / 0.652 | 0.574 / 0.619 | 0.052 | 3.57 / 3.21 |
| N25 BASE | 0.686 / 0.701 / 0.693 | 0.652 / 0.676 | 0.048 | 2.21 / 2.00 |
| N25 KV | 0.855 / 0.859 / 0.856 | 0.847 / 0.851 | 0.044 | 1.82 / 1.65 |

### 경계 보조 (모든 채널 같은 규칙, 주 결과 아님)

| N | R lo raw → 보정 | R hi | R DIRECT | R PRED lo | R PRED hi |
|---|---|---|---|---|---|
| 28 | 0.8936 → 0.8932 | 0.8900 → 0.8897 | 0.9075 → 0.9063 | 0.8744 → 0.8747 | 0.8708 → 0.8701 |
| 25 | 0.9437 → 0.9477 | 0.9411 → 0.9454 | 0.9490 → 0.9538 | 0.9538 → 0.9508 | 0.9464 → 0.9381 |

### 사후 진단

- 사건 재현(replay)은 아직 하지 않았다(사용량 한도로 중단). 다음 작업에서 한다.

### 사전 예측 대조

| 예측 | 결과 |
|---|---|
| N28 기준 2 통과 쪽, hi 문턱 근처(차 0.01–0.03) | **빗나감**: −0.033 / −0.037 FAIL |
| N28 기준 1 문턱 근처 0.01–0.025 | 적중: 0.014 / 0.017 |
| N25 DIRECT 0.96–0.97 | 근접: 0.949 |
| 감소 두 N CONFIRMED | 적중 |
| DIRECT가 RECON보다 15–25 % 큼 | 적중: 18.0–21.1 % |
| tau 위반 0, 0.01 ms 기준은 수십 건/lifecycle | 적중 |

## 핵심 발견

1. 교정한 검사로 B 40 lifecycle 모두 DIRECT가 유효했다(재측정 0). 장시간 정합성이 본 측정에서 확인됐다.
2. 원고 비용(RECON)은 독립 시간(DIRECT)의 KV/BASE 비와 두 N 모두 0.02 안에서 맞는다. 가격 기반 비가 1에서 조금 더 멀다(context 비용이 두 구성에 공통으로 더해지는 방향).
3. 예측(PRED)은 N25에서 맞고, N28에서는 DIRECT보다 0.033–0.037 낮아 기준을 넘었다.
4. 비용 감소는 독립 시간 채널에서 두 N 모두 CONFIRMED다(CI 상한 0.930, 0.963).

## 해석

- N28 FAIL은 예측 FAIL이다. 검사 결함이나 실행 결함이 아니다.
- 크기 분해(사후, 판정 아님): PRED − DIRECT −0.033(lo) = (PRED − RECON −0.019) + (RECON − DIRECT −0.014). 앞부분은 같은 가격 함수에서 시뮬레이션 사건과 관측 사건의 차이(활동량)이고, N28 KV 재사용 과대 예측(+0.05)과 같은 방향이다. 뒷부분은 가격과 실제 실행 시간 범위의 차이다.

## 확인되지 않은 사항

- HW_ACTIVE `NA`. mixed step의 prefill·decode 몫 분리 없음.
- 대기 proxy는 HTTP 지연을 포함한다.

## 실패 / 무효 시도

- 없음(INVALID 0, 검사 결함 0).

## 연구 원칙에 미치는 영향

- 실패한 예측 파일을 바꾸지 않았다. N28 FAIL을 그대로 기록한다. 같은 N·seed로 반복하지 않는다.

## 다음 작업

- Advisor 결정: N28 PRED FAIL의 원고 반영. 사후 분해는 활동량(재사용 과대 예측)과 시간 범위 차이를 가리킨다.

## 재현 정보

- **선등록 commit `d4b55140c4ad988f059b4381da0da2bdc06d8de3`(2026-10-09 10:35:37 UTC) → N28 측정 시작 10:35:40 UTC**(`start_commit.required.txt` = `d4b5514`). 판정 11:52:39, 자동 commit `230c3cf`.
- N25 시작 12:04:58 UTC(`start_commit.optional.txt` = D 판정 commit `e54fc60`. B 규칙·script는 `d4b5514`에서 바뀌지 않음), 판정 13:16:57, 자동 commit `0223699`.
- 예측 `plans_b/PREDICTIONS_B11.json` SHA256 `7971d6b4b2c0c12e…`, 순서 `ORDER_B11.json` `dfa56b092259a000…`, plan 목록 `INDEX.json` `0d5b1f59873ed351…`
- run dir(비추적): `results/gpu/g11/b/20261009T1035Z/`(`sequence.log`, lifecycle 40, `verdict_required.json`, `verdict_optional.json`, `judge_*.stdout`)
- 환경: [GTASK26](GTASK26.md)과 같다.
