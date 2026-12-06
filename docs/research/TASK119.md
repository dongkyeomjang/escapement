# TASK119 — 심사 의견 대응 마무리: gpu-a6000(GTASK23–30) 병합, CTXGROW 결과 반영, 워크로드 고정 재도착 모형의 관측 대조

## 상태

DONE

## 날짜

2026-12-07

## 목적

[TASK118](TASK118.md)에서 남긴 GPU 세션 작업(지시문 G-11)이 끝났다. 그 결과를 main에 들이고, 심사 의견 항목 2의 단순 모형 정의에 대한 사용자 결정을 기록하며, 그 정의로 CTXGROW 관측과 대조한다.

## 배경

관련 TASK:

- [TASK118](TASK118.md) — 심사 의견 대응의 Mac 쪽 계산과 지시문 G-11. 이 TASK가 그 후속이다
- [gpu/GTASK30](gpu/GTASK30.md) — CTXGROW 선등록 측정(작업 A·C)과 기존 로그 재집계(작업 B). `PARTIAL`
- [gpu/GTASK23](gpu/GTASK23.md)–[gpu/GTASK28](gpu/GTASK28.md) — 2026-10-08–09의 GPU 측정(직접 실행 시간, 8 대 512 token). GTASK29는 기록 문서 없이 판정 파일만 있다(`experiments/gpu/g11/c_result/verdict.json`)
- [TASK112](TASK112.md) — 직전 gpu branch 병합(GTASK22까지)

## 시작 상태

- main `3718566`, `origin/gpu-a6000` `c6ff981`(G-11 상태 파일 `STATE: DONE`, 2026-12-06 20:30 UTC)
- 장치 측정 없음. Python 3.14(Mac), 표준 라이브러리와 `src/continuum`만 사용

## 수행 내용

1. **사용자 결정(2026-12-07)**: 심사 의견의 "재도착 시각을 고정한 단순 모형"은 재도착 시각을 **워크로드만으로 미리 정한** 모형으로 읽는다. [ARRIVAL_ABLATION_PLAN.md](ARRIVAL_ABLATION_PLAN.md) §2의 `fix_iso`(각 slot을 혼자 실행한 도착 열 = 혼자 실행될 때의 처리 시간 + 계획된 도구 대기, 직전 완료 시각을 하한으로)가 그것이다. 논문의 비교는 `fix_iso` 하나만 쓴다. 기준 구성의 시뮬레이션 도착 열로 고정하는 `fix_ref`는 기록으로 남기되 논문 본문에서 뺀다.
2. CTXGROW에 대한 `fix_iso` 예측을 측정 시작 뒤·관측값 commit 전에 기록했다(`3718566`, PLAN §8). GPU 세션의 선등록(`a541581`)에는 `full`과 `fix_ref`만 있었다.
3. `origin/gpu-a6000` `c6ff981`을 main에 병합했다(`d07458c`). 변경은 `experiments/gpu/`와 `docs/research/gpu/`뿐이다(251 파일).
4. `fix_iso` 예측과 CTXGROW 필수 묶음 관측을 PLAN §8에서 고정한 방식으로 대조했다([arrival_ablation/ctxgrow/CTXGROW_COMPARE.md](arrival_ablation/ctxgrow/CTXGROW_COMPARE.md)).

## 변경된 파일

- `experiments/npu/analysis/arrival_ablation_ctxgrow_compare.py` (신규)
- `docs/research/arrival_ablation/ctxgrow/CTXGROW_COMPARE.md`, `ctxgrow_compare.json` (신규, 스크립트 출력)
- `docs/research/TASK119.md`, `docs/research/INDEX.md`
- 병합으로 들어온 GPU 영역 파일(GPU 세션 소유, 내용 수정 없음)

## 실험 또는 검증 방법

- 병합: `git merge --no-ff origin/gpu-a6000`, 충돌 없음. GPU 영역 밖 변경 0.
- 대조 스크립트는 예측 파일의 `full` 값이 GPU 세션이 판정에 쓴 `pred_reuse_lo/hi`와 같은지 먼저 확인한다(16/16, 차 < 5 × 10⁻⁷).
- 예측은 prefill 비용 하한·상한 설정의 평균. 관측 비용 비는 직접 실행 시간(DIRECT) 쌍 비의 중앙값, 예측 비용 비는 plan 합산 호출당 가격의 비. 호출 수는 평가 구간 안에서 보낸 요청 수(turn 0 포함), 로그에서 직접 센 값.

## 결과

### CTXGROW 선등록 판정 (GTASK30, 필수 묶음 r0–r4, GPU 세션의 판정 JSON 그대로)

- `requested_condition`: N 24(동시 실행 상한 부근)·30(포화), 구성 BASE 3,617 / POOL 4,117 / POOL+GRID 4,117 / POOL2 4,617 block, 이후 turn segment는 TraceLab 대기 구간별 분포에서 추출해 `[8, 512]`로 절단
- `observed_condition`: 70/70 lifecycle 유효, preemption 0, 관측 대기열 평균 7.2–7.5(N24)·12.3–13.5(N30), 부하 영역 사전 분류 8/8 일치
- `condition_reached`: YES

| 항목 | 판정 |
|---|---|
| 요청 단위 재사용률 | PASS (MAE 0.016 / 0.014, 최대 0.068) |
| token 단위 재사용 비율 | PASS (MAE 0.022 / 0.021, 최대 0.078) |
| 비용 비(DIRECT 참조) | **FAIL** — lo 6/6 PASS, hi 5/6(N30 POOL: 예측 0.850 대 관측 0.888) |
| 순위, 점유 분포 | PASS |
| 선택 격차 | PASS — 두 N 모두 추천 POOL2 = 관측 최저, 격차 0 [0, 0] |
| 용량 확장 대비 이득 `POOL2/POOL` | N24 0.985 [0.982, 0.992], N30 0.928 [0.846, 0.974], 둘 다 이점 확인 |
| `POOL+GRID/POOL` | N24 1.0005 [0.992, 1.008], N30 0.996 [0.968, 0.9996] |
| 작업 C(`full` 대 `fix_ref`) | `부분` — 호출 수 비 0.138 대 0.631, 요청 재사용 0.046 대 0.076 |

### `full` 대 `fix_iso`, CTXGROW 필수 묶음 (이 TASK의 계산)

| 지표 | 조건 수 | `full` Σ\|오차\| (평균, 최대) | `fix_iso` Σ\|오차\| (평균, 최대) |
|---|---|---|---|
| 요청 단위 재사용률 | 8 | 0.121 (0.015, 0.064) | 2.502 (0.313, 0.555) |
| token 단위 재사용 비율 | 8 | 0.170 (0.021, 0.072) | 2.692 (0.336, 0.561) |
| BASE 대비 비용 비 | 6 | 0.051 (0.009, 0.018) | 0.715 (0.119, 0.227) |
| BASE 대비 호출 수 비 | 6 | 0.138 (0.023, 0.046) | 0.755 (0.126, 0.229) |

- PLAN §8 판정: **완료 기반 계산 필요**(요청 재사용과 호출 수 비 모두에서 `full` 합 ≤ 0.5 × `fix_iso` 합).
- 구성 선택: `fix_iso`의 추천도 두 N 모두 POOL2 = 관측 최저(격차 0). **선택은 두 모형에서 구별되지 않는다.**
- `fix_iso` 오차의 방향은 일정하지 않다: N24 POOL2는 재사용 과대(0.966 대 0.921)·호출 수 비 과대(1.281 대 1.052), N30은 모든 구성에서 재사용 과소(예: POOL 0.199 대 0.747).

## 핵심 발견

1. **class** — 재도착 시각을 워크로드만으로 미리 정하면(대기열 지연을 모르면) 대기열이 있는 조건의 재사용률을 예측하지 못한다. 새 워크로드에서 관측 전에 기록한 예측으로 확인했다(평균 절대 오차 0.313 대 0.015). 근거가 구현에 국한되지 않는 이유: 고정 시각표에 빠진 것은 대기열 지연이고, 이는 KV 규칙이나 가속기와 무관하게 부하에서 생긴다. 크기(0.3)는 **stack**·워크로드에 따른다.
2. **class** — 그 오차는 한 방향이 아니다. 용량이 부족한 구성에서는 과소, 용량이 충분한 구성에서는 과대가 나온다(NPU 정상 상태 33개 조건과 CTXGROW에서 같은 양상). 일정한 보정으로 없앨 수 없다.
3. **stack** — 이 후보 집합(용량이 클수록 유리)에서는 재사용률을 크게 틀리는 모형도 같은 구성을 고른다. 구성 선택의 차이는 NPU 정상 상태(일치 10/11 대 6/11)에서만 보였다.
4. **stack** — 실제 분포를 반영한 문맥 증가(plan별 평균 255–273 token, 문맥 1,600 → 4,000)에서 주 예측기의 재사용 오차는 판정 기준 안이고, 덧붙는 양 8 → 분포 → 512에서 과대 예측이 +0.002 → +0.010 → +0.050으로 커진다(짝 비교 아님).

## 해석

- 심사 의견 항목 2의 답은 "저부하에서는 워크로드로 고정한 시각표로도 충분하고(NPU N ≤ 10 재사용 MAE 0.020), 대기열이 생기면 완료 시각으로 계산해야 한다"이다. CTXGROW는 이를 관측 전 예측으로 뒷받침하는 사례다.
- GPU 세션 판정의 `부분`(`fix_ref` 대상)은 "구성 변경이 재도착을 앞당기는 효과"만 뺀 모형이 재사용률을 비슷하게 맞힌다는 뜻이며, 이 TASK의 `fix_iso` 결과와 모순되지 않는다. `fix_ref`는 BASE의 대기열 지연을 이미 담고 있다.

## 확인되지 않은 사항

- `fix_iso` 예측은 선등록이 아니다. 측정 시작(2026-12-06T15:15:52Z) 뒤, 첫 판정 commit(`8e60b86`, 17:48Z) 전인 15:26Z에 commit했다. 계산은 plan·구성·`c_long`만 읽었다.
- 시각표에서 처리 시간을 뺀 더 단순한 형태(직전 도착 + 도구 대기)는 계산하지 않았다.
- 비용 비 hi FAIL의 원인은 분석하지 않았다(GTASK30의 사전 예측은 "N30에서 DIRECT 비가 가격 비보다 1에 가깝다"는 위험을 적어 두었다).

## 실패 / 무효 시도

- 추가 묶음 판정 JSON의 작업 C 값은 판정 script 결함(replicate 수가 다른 cell끼리 나눔)으로 무효다. GPU 세션이 script를 고치지 않고 사후 재계산을 따로 적었다(GTASK30). 필수 묶음 판정에는 영향이 없다.

## 연구 원칙에 미치는 영향

- 비교 기준선의 정의는 심사 의견의 문구에 맞춘다. 더 유리한 변형(`fix_ref`)을 주 비교로 두었던 [TASK118](TASK118.md)의 서술은 이 TASK로 대체한다.
- 병합된 `docs/research/gpu/`의 일부 CSV는 CRLF 줄 끝이다. GPU 세션이 기록한 SHA256을 보존하려고 고치지 않았다.

## 다음 작업

- 원고 반영(사용자 소관): 수정안의 `[GPU]` 자리에 위 결과를 넣는다.
- 결과 색인(`results/tables/`)에 GTASK23–30을 넣는 일은 하지 않았다. 원고 표와 색인의 대조가 필요하면 별도 지시로 한다.

## 재현 정보

```bash
env -u PYTHONPATH python3 experiments/npu/analysis/arrival_ablation_ctxgrow.py \
    --ref origin/gpu-a6000 --out-dir docs/research/arrival_ablation/ctxgrow     # 예측(3718566)
python3 experiments/npu/analysis/arrival_ablation_ctxgrow_compare.py \
    --out-dir docs/research/arrival_ablation/ctxgrow                            # 관측 대조
```

- 병합 commit `d07458c`(부모 `3718566`, `c6ff981`)
- 선등록 commit: GPU 측정의 선등록은 `a541581`(2026-12-06T15:15:32Z), 측정 시작 15:15:52Z. 이 TASK 자체는 측정이 없다. `fix_iso` 예측 commit `3718566`은 측정 시작 뒤·관측 commit 전이다(위 "확인되지 않은 사항")
