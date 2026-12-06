# GTASK28 — 긴 prefix의 prefill / mixed 비용 통제 실험 (G-11 작업 D)

## 상태

DONE — H_L `SUPPORTED`(9/9 그룹). C 관문 4조건을 충족했다. 개발·통제 실험이며 multi-turn blind 검증이 아니다(태그 `development`).

## 날짜

2026-10-09

## 목적

GPU 지시문 G-11 §4. [GTASK25](GTASK25.md) 사후 진단의 가설을 통제 조건에서 확인한다. 가설은 "재사용된 긴 prefix 위의 prefill / mixed step 실행시간이 prefix 길이 L에 따라 늘어나고, 원고 가격 함수(prefill token 수만 씀)에는 이 항이 없다"는 것이다. GTASK25의 사후 배율은 입력으로 쓰지 않았다.

## 배경

- [GTASK25](GTASK25.md): LONG_TOOL에서 실제 시간이 시뮬레이터보다 11–13 % 느렸다. decode는 F1(c_long)과 맞았고, 긴 문맥 mixed step은 DIRECT 142 대 가격 108 ms였다. 재사용 과대 예측의 원인으로 추정했으나 확인하지 못했다.
- 선등록 [G11_D_PREREG.md](G11_D_PREREG.md)

## 시작 상태

- HEAD `230c3cf`(B N28 판정 자동 commit), GPU idle. exec 층 `60bcc2a5…` 그대로.

## 수행 내용

1. 격자·순서(`d_order.json`), runner `d_run.py`, 분석 `d_analyze.py`, driver `run_d.sh`를 작성했다.
2. 개발 시험 2회(life 9·8, 판정 미사용)를 돌렸다.
   - `/reset_prefix_cache`의 빈 응답을 JSON으로 읽어 한 번 실패했고, 전용 호출로 고쳤다.
   - L = 0에서 client `cached_tokens` field가 없는 것을 보고 서버 `[GPFX] LOOKUP` hit 대조를 넣었다.
3. 선등록 commit `e2f0506`(11:56:29 UTC) 뒤 driver를 실행했다(`run_d_then_b25.sh`, D 후 B N25). 3 lifecycle 모두 유효였고 재실행은 0이었다(11:56:29–12:04:57). 분석 1회 후 `d_result/analysis.json`이 자동 commit됐다(`e54fc60`).

## 변경된 파일

- 선등록 `e2f0506`: `docs/research/gpu/G11_D_PREREG.md`, `experiments/gpu/g11/{d_run.py, d_analyze.py, make_d_order.py, d_order.json, run_d.sh, run_d_then_b25.sh, d_order_MANIFEST.json}`
- 자동 commit `e54fc60`: `experiments/gpu/g11/d_result/analysis.json`
- 기록 commit: `docs/research/gpu/GTASK28.md`, `GPU_INDEX.md`, `GPU_RESULTS_SUMMARY.md`

## 실험 또는 검증 방법

- 격자: L ∈ {0, 1,536, 3,584, 5,632}, q ∈ {128, 512, 1,024}, d ∈ {0, 4, 7} = 36 cell. 3 lifecycle이 각각 고정 shuffle 순서로 전 격자를 돈다. lifecycle 2가 holdout이다.
- 서버: B와 같은 인자 + pool 4,400(동시 예약 상한 2,126), `VLLM_SERVER_DEV_MODE=1`(prefix cache reset 전용)
- cell 절차:
  1. reset(로그 확인)
  2. prime prefix(L)
  3. decode d개 시작(prompt 2,880, 문맥 약 2,900–2,960)
  4. probe 23개(준비 3 + 측정 20). prefix + 고유 q, `max_tokens` 1
  5. decode stream 종료 → 서버 idle 확인
- probe step: [송신, 수신] 안의 `[GSTEP]` 중 max query > 1인 줄 1개. 실제 d = reqs − 1, 실제 prefill = toks − d. DIRECT = prep + run(G-11 검사).
- 도달: 측정 probe 20개 모두 step 1개, LOOKUP hit = L, client `cached_tokens` = L(L = 0이면 field 없음 허용), p = q, d 일치.
- Population: lifecycle × cell마다 측정 probe step 20개. 반복 단위는 lifecycle 3개다.
- Unit: step DIRECT ms. Source: `[GSTEP]`·`[GEXEC]`·`[GPFX]`, client 응답. Device: A6000 `4485e769…`

## 결과

### 유효성

| 항목 | 값 |
|---|---|
| lifecycle 유효 | 3/3, preemption 0, 재실행 0 |
| prefix cache reset 성공 로그 | 36/36 × 3, 실패 0 |
| exec 검사 | join 오류 0, tau 위반 0, 종료 시 미배출 2 step(마지막) |
| 도달 cell | **108/108**(NOT_REACHED 0). 실제 d·q·hit 모두 요청값과 같음 |
| step mode | 모든 probe step `NONE`(eager). pure(d = 0)·mixed(d = 4·7) 모두 |
| 실제 Σ L_decode (중앙) | d = 4: 11,689(11,682–11,732), d = 7: 20,457(20,457–20,544) |
| cell 중앙값의 lifecycle 간 범위 | 중앙 0.85 ms, 최대 3.85 ms |

### cell 중앙 DIRECT (ms, lifecycle 0 / 1 / 2)

| q, d | L = 0 | 1,536 | 3,584 | 5,632 |
|---|---|---|---|---|
| 128, 0 | 20.2 / 18.6 / 19.6 | 21.4 / 22.4 / 22.1 | 25.9 / 25.1 / 22.1 | 27.3 / 25.4 / 29.2 |
| 128, 4 | 25.2 / 25.7 / 25.3 | 27.4 / 27.4 / 26.9 | 29.3 / 29.0 / 29.4 | 31.1 / 30.9 / 31.3 |
| 128, 7 | 28.5 / 28.8 / 29.1 | 30.9 / 31.2 / 31.2 | 32.5 / 32.6 / 32.7 | 34.8 / 34.8 / 34.6 |
| 512, 0 | 43.5 / 44.0 / 43.7 | 48.7 / 49.2 / 49.2 | 57.6 / 57.5 / 56.3 | 65.2 / 65.1 / 65.1 |
| 512, 4 | 56.1 / 56.6 / 56.7 | 61.9 / 61.2 / 61.6 | 67.2 / 68.8 / 68.4 | 76.4 / 77.1 / 76.8 |
| 512, 7 | 60.9 / 61.0 / 61.5 | 65.3 / 65.9 / 65.4 | 71.3 / 73.4 / 72.9 | 80.8 / 81.3 / 80.4 |
| 1,024, 0 | 77.9 / 79.9 / 78.4 | 89.6 / 90.8 / 90.5 | 102.4 / 103.0 / 104.0 | 119.2 / 116.9 / 118.8 |
| 1,024, 4 | 99.6 / 99.6 / 98.8 | 106.9 / 108.9 / 110.4 | 122.3 / 123.4 / 124.7 | 136.9 / 139.0 / 135.8 |
| 1,024, 7 | 106.1 / 106.3 / 105.5 | 114.9 / 114.0 / 114.9 | 125.5 / 128.8 / 127.7 | 140.8 / 139.9 / 143.7 |

### H_L 판정 (선등록 규칙)

- 9/9 그룹에서 세 lifecycle의 L 기울기가 모두 양수이고, 중앙 Δ(5,632 − 0)이 1 ms를 넘었다 → **`SUPPORTED`**.
- 중앙 Δ: q = 128은 5.8–7.0 ms, q = 512는 19.9–21.3 ms, q = 1,024는 34.7–40.4 ms다.
- 그룹별 기울기(M2, ms / 1,000 token):

| q | d = 0 | d = 4 | d = 7 |
|---|---|---|---|
| 128 | 1.28 | 0.96 | 1.05 |
| 512 | 3.85 | 3.58 | 3.56 |
| 1,024 | 6.84 | 6.89 | 6.09 |

### decode 통제

- 같은 cell 안 decode-only step(d = 4·7, 같은 문맥)의 DIRECT 중앙은 d = 4에서 16.01 ms, d = 7에서 18.10 ms다. GTASK25 F1 예측은 15.75, 17.76 ms다.
- 72 cell의 상대오차는 중앙 +1.7 %, 최대 2.3 %다. decode 항은 맞는다.
- mixed 값에서 이 decode 값을 뺀 차는 진단 잔차일 뿐이며, 독립 측정한 prefill 시간이라 부르지 않는다.

### 탐색 적합 (lifecycle 0·1 적합, lifecycle 2 holdout, 다시 적합하지 않음)

| 모형 | 적합 RMSE | holdout MAE | holdout 최대 | 최대 상대 (전체 / mixed) |
|---|---|---|---|---|
| M0 μ_qd | 9.41 | 7.37 | 21.63 | 0.243 / 0.185 |
| **M1 μ_qd + γ·q·L** | 1.07 | 0.80 | 3.47 | 0.119 / **0.025** |
| M2 μ_qd + β_qd·L | 0.81 | 0.67 | 3.69 | 0.105 / 0.026 |
| M1d (d마다 γ_d) | 0.98 | 0.75 | 3.37 | 0.115 / 0.023 |

- 단위는 ms다.
- **γ = 6.618 × 10⁻⁶ ms/token²**. γ_d는 d = 0 6.89, d = 4 6.79, d = 7 6.17(× 10⁻⁶)이고 max/min 1.12다.
- M1의 holdout 최대 상대 잔차 0.119는 L5632 q128 d0(순수 prefill, 작은 q)에서 나왔다. 그 cell은 lifecycle 간 범위도 3.85 ms로 가장 컸다.
- C 관문(선등록): H_L 지지 ✓, mixed cell 전부 도달 ✓, γ_d 비 1.12 ≤ 1.5 ✓, M1 holdout mixed 상대 잔차 0.025 ≤ 0.10 ✓ → **adoptable** → 선택 작업 C([GTASK29](GTASK29.md))를 실행했다.

### 사전 예측 대조

| 예측 | 결과 |
|---|---|
| H_L SUPPORTED | 적중 |
| q = 128 그룹은 1 ms 문턱 근처 | 빗나감: Δ 5.8–7.0 ms로 문턱보다 훨씬 큼 |
| γ_d 비 ≤ 1.5 | 적중(1.12) |
| decode 통제 ±3 % | 적중(최대 2.3 %) |

## 핵심 발견

1. 재사용 prefix 길이 L은 prefill·mixed step 실행시간을 늘린다. q = 1,024에서 L = 5,632이면 +35–40 ms(+33–52 %)이고, 순수 prefill과 mixed(d = 4·7)에서 같은 크기다.
2. 단일 항 γ·q·L이 mixed cell을 holdout 2.5 % 안에서 설명한다. 다만 q당 기울기는 q가 작을수록 크다(q = 128: β/q ≈ 8–10 × 10⁻⁶, q = 1,024: 6–7 × 10⁻⁶). 이 차이는 작은 q의 순수 prefill cell에서 상대 잔차(최대 12 %)로 남는다.
3. decode 항(F1)은 같은 cell의 decode-only step에서 2.3 % 안으로 맞는다.

## 해석

- GTASK25의 가설("긴 prefix 위 prefill 시간의 누락")을 통제 자료가 지지한다. 구현 수준의 귀속(attention kernel 등)은 확인하지 않았다.
- 원고의 가격 함수는 이 항이 없으므로, 긴 도구 출력에서는 사건 진행 시간이 짧게 잡힌다(재사용 과대 예측 방향). 원고 문구는 고치지 않는다.

## 확인되지 않은 사항

- FULL / PIECEWISE mode의 prefill(모든 probe step이 eager NONE이었다)
- q > 1,024, L > 5,632, d = 8(격자 밖)
- 한 step에 prefill chunk가 여러 개인 경우(probe는 chunk 1개)

## 실패 / 무효 시도

- 개발 시험 첫 시도의 reset 응답 해석 오류(빈 본문). 보존 경로: `results/gpu/g11/d_dev/20261009T1153Z/life9.failed_reset_json`. 선등록 측정 INVALID는 0이다.

## 연구 원칙에 미치는 영향

- 요청값(L·q·d)과 실제값(LOOKUP hit, scheduled prefill, 실제 decode 수, mode, Σ L_decode)을 따로 기록했다. hit 0일 때 없는 `cached_tokens`를 0으로 채우지 않았다.

## 다음 작업

- [GTASK29](GTASK29.md): 선택 작업 C(새 시간 모형 확증).

## 재현 정보

- **선등록 commit `e2f0506ca83a0bb24b5afcb318d6f574681d8e8d`(2026-10-09 11:56:29 UTC) → 측정 시작 11:56:29 UTC.** 같은 초이지만 `start_commit.txt` = `e2f0506`이므로 commit이 먼저다. 종료 12:04:57, 분석·자동 commit `e54fc60` 12:04:58.
- run dir(비추적): `results/gpu/g11/d/20261009T1156Z/`(life0–2, `analysis.json`, `sequence.log`), 개발 시험 `results/gpu/g11/d_dev/20261009T1153Z/`
- 순서 seed 20265460, prompt seed 20265400 + 100,000·life + 1,000·position. manifest `g11/d_order_MANIFEST.json`
- 환경: [GTASK26](GTASK26.md)과 같다. + `VLLM_SERVER_DEV_MODE=1`(D 서버만)
