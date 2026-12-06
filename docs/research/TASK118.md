# TASK118 — 학위논문 심사 의견 대응: 재도착 고정 모형 비교(정상 상태), TraceLab 문맥 증가 분석, GPU 지시문 G-11

## 상태

PARTIAL

이 세션(Mac)이 맡은 계산·분석·지시문은 끝났다. 심사 의견 항목 3·4의 새 측정과 GPU 로그 재집계는 GPU 세션의 몫이며 아직 시작하지 않았다([THESIS_REVISION_GPU_DIRECTIVE.md](THESIS_REVISION_GPU_DIRECTIVE.md)).

## 날짜

2026-12-05

## 목적

학위논문 심사 의견(2026-12-05, 4항목, 제출 기한 2026-12-10)에 대해 장치 측정 없이 할 수 있는 것을 한다.

1. 항목 2: 재도착 시각을 고정한 단순 모형과 완료 시각 기반 모형을 정상 상태 NPU 33개 조건에서 비교한다.
2. 항목 3: TraceLab v0.0.2 공개본에서 턴별 문맥 증가량과 도구 대기 시간의 관계를 분석하고, 문맥 증가 워크로드의 입력표를 만든다.
3. 항목 3·4의 GPU 측정을 넘길 지시문을 쓴다.

## 배경

관련 TASK:

- [TASK68](TASK68.md) — 재도착 고정 스위치(`fixed_arrivals`), 2회 요청 워크로드 N = 6·8·10에서 4 대 4
- [TASK75](TASK75.md) — 이후 turn segment 8 token 결정(D1). 당시 근거: TraceLab 요약에 token 수가 없음
- [TASK48](TASK48.md), [TASK31](TASK31.md) — TraceLab 출처와 요약 산출물
- [TASK82](TASK82.md), [TASK87](TASK87.md), [TASK95](TASK95.md), [TASK102](TASK102.md) — 정상 상태 33개 조건의 관측과 선등록 `sim` 예측
- [TASK117](TASK117.md) — 작업 E(N19 사전 선택)·C·B·D. 원고에 아직 반영되지 않았다

## 시작 상태

- HEAD `9222d72`, branch `main`, `?? docs/장동겸_학위논문.docx`(사용자 파일, 이 TASK에서 stage하지 않음)
- 장소: 사용자 Mac(`/Users/kyeom/Project/escapement`), Python 3.13.1, numpy 없음. NPU 서버 사용 불가, 원시 run 로그 없음(`results/tables`만 있음)
- 새 장치 측정 0, compile 0, 설치 0. 다운로드 1건(사용자 승인): TraceLab v0.0.2 `syfi_coding_trace.jsonl.gz`

## 수행 내용

1. TraceLab 공개본을 저장소 루트 `tracelab/`에 내려받고(100,939,722 byte, SHA256 `11ce51ec0a25e3d1d95b025bca2f7d1647e47571eb7cc968acd5fc64d4b4fb65` = release 표기와 일치) `.gitignore`에 `/tracelab/`을 넣었다.
2. `experiments/workload/tracelab_context_growth.py`: 한 세션의 연속 호출 쌍에서 도구 대기 `W`, 문맥 증가 `G`, 직전 출력 `O`, 덧붙인 양 `S = G − O`, 문맥 길이 `L`을 집계. 표준 라이브러리만 사용, `-I`로 실행.
3. `src/continuum/sim/engine.py`: `fixed_arrivals`가 세션 교체(successor)의 첫 호출 `(j, 0)`을 덮게 하고, `fixed_arrivals_causal`(기본 `False`)을 추가했다 — 켜면 도착 = `max(고정 시각, 직전 완료 + client_overhead_s)`. 두 스위치가 꺼진 경로는 바뀌지 않는다.
4. `experiments/npu/analysis/arrival_ablation_mt.py`: `full`/`fix_ref`/`fix_iso` 세 모형을 33개 조건에 계산. 회귀 점검 후 정의 문서 [ARRIVAL_ABLATION_PLAN.md](ARRIVAL_ABLATION_PLAN.md)를 **본 계산 전에 commit**(`cd674de`, 13:25:52)하고 13:25:56에 본 계산을 실행했다.
5. 도구 대기 구간별 `S`의 역 CDF를 `docs/research/tracelab/segment_by_wait_band.json`으로 냈다.
6. GPU 세션용 지시문 [THESIS_REVISION_GPU_DIRECTIVE.md](THESIS_REVISION_GPU_DIRECTIVE.md)(G-11).
8. (2026-12-06 추가) 사용자 지적 — 항목 2의 사후 비교만으로는 약하다. 비용 비 쪽 결과는 구조적으로 정해지는 면이 있다(핵심 발견 2). `src/continuum/sim/paged.py`가 같은 두 스위치를 읽게 하고(스위치 꺼짐 경로: `tests/gpu_sim_parity.py` 수정 전후 44 cell 차이 0·출력 JSON byte 동일, NPU 회귀 99/99 유지), 지시문 G-11의 작업 C를 "새 GPU 측정에 두 모형의 예측을 측정 전에 함께 기록하는 사전 비교"로 바꿨다. 주 지표는 비용 모형과 무관한 평가 구간 호출 수의 비다.
9. (2026-12-06 추가) push 뒤 `origin/gpu-a6000`을 fetch해 main에 없는 11 commit(GPU 지시문 G-10, GTASK23–25, 2026-10-08)을 확인했다 — 직접 실행 시간 계측(GTASK23), 포화 구간 10쌍 비용 비(GTASK24, 선등록 `NA`·사후 통과), **이후 segment 8 대 512 token의 재사용·비용 측정(GTASK25)**. main의 INDEX에는 이 묶음이 없어 이 TASK의 초안 단계에서 놓쳤다. 이 세션의 지시문 번호를 G-11로 바꾸고 G-10 산출물 위에 올리도록 고쳤다(§1.5, §3.2).
10. (2026-12-06–07 추가) 항목 2 보강 계산. 정의를 [ARRIVAL_ABLATION_PLAN.md](ARRIVAL_ABLATION_PLAN.md) §7로 계산 전에 commit(`b1ac758`, 2026-12-06 23:46:03 KST 직전)한 뒤 실행했다. (가) NPU를 조건별 주 예측기 설정으로 다시 계산(`--predictor main`, 회귀 99/99) — 원고 표의 시뮬레이터 값과 같은 출발점. (나) GPU 17개 조건(`arrival_ablation_gpu.py`, 회귀 80/80, 통합 엔진이 이 Mac에서 커밋된 GPU 예측을 그대로 재현). GPU는 `GPU_REUSE_SUPPLEMENT.md` §1.3의 turn ≥ 1 요청 수로 **관측 호출 수의 비**를 만들어 비용 모형과 무관한 지표로 대조했다.
11. (2026-12-07 추가) GPU 무인 실행이 push한 `gpu-a6000`에서 10월 9일 묶음(GTASK26–29, 그때까지 GPU 서버 local에만 있던 33 commit)을 확인했다 — 검사 규칙 교정(GTASK26), 새 seed 독립 시간 확증(GTASK27: 재구성 비 대 DIRECT 0.02 이내 PASS, N28 예측 −0.033/−0.037 FAIL, N25 PASS), 긴 prefix prefill 통제 실험(GTASK28: H_L SUPPORTED 9/9), 8 대 512 token 재확증 10 replicate(GTASK29, 판정 파일만 있음: 현재 예측기 요청 재사용 최대 오차 +0.092·token +0.102로 C1·C2 FAIL, qL 시간 모형은 최대 0.053으로 줄였으나 채택 기준 미충족). 원고 수정안과 Notion 요약의 항목 3·4를 이 결과로 갱신했다. main의 INDEX·결과 색인 반영은 `gpu-a6000` merge 때 한다.
7. 원고 수정안을 `docs/장동겸_학위논문_수정안.md`에 썼다(원고와 같이 저장소 밖 관리, commit하지 않음).

## 변경된 파일

- `.gitignore`
- `src/continuum/sim/engine.py`
- `src/continuum/sim/paged.py` (2026-12-06)
- `experiments/workload/tracelab_context_growth.py` (신규)
- `experiments/npu/analysis/arrival_ablation_mt.py` (신규)
- `experiments/npu/analysis/arrival_ablation_gpu.py` (신규, 2026-12-07), `docs/research/arrival_ablation/{main,gpu}/` (신규)
- `tools/unattended_agent.sh`, `docs/research/G11_UNATTENDED_PROMPT.md` (신규, 무인 실행)
- `docs/research/ARRIVAL_ABLATION_PLAN.md`, `docs/research/arrival_ablation/{ARRIVAL_ABLATION.md, arrival_ablation.json, arrival_ablation_cells.csv}` (신규)
- `docs/research/tracelab/{CONTEXT_GROWTH.md, context_growth.json, segment_by_wait_band.json}` (신규)
- `docs/research/THESIS_REVISION_GPU_DIRECTIVE.md`, `docs/research/TASK118.md` (신규), `docs/research/INDEX.md`

## 실험 또는 검증 방법

```bash
python3 -I experiments/workload/tracelab_context_growth.py \
    --trace tracelab/syfi_coding_trace.jsonl.gz \
    --json docs/research/tracelab/context_growth.json \
    --md docs/research/tracelab/CONTEXT_GROWTH.md \
    --segment-table docs/research/tracelab/segment_by_wait_band.json
env -u PYTHONPATH python3 experiments/npu/analysis/arrival_ablation_mt.py --check-only
env -u PYTHONPATH python3 experiments/npu/analysis/arrival_ablation_mt.py --out-dir docs/research/arrival_ablation
```

`requested_condition` / `observed_condition` / `condition_reached`: 해당 없음(계산).

- 재도착 비교 — population: 정상 상태 NPU 33개 조건(N ∈ {6, 8, 10, 12, 13, 14, 15, 16, 17, 18, 20} × BASE·BATCHONLY·TUNED), 조건당 plan r0–r4. unit: 재사용률(무차원, 요청 단위), 비용 비(무차원). source: 예측은 plan + descriptor(`RBLN_CA25_V2`), 관측은 `results/tables/P02·P03·P11·P13`. device scope: 관측 run의 원 scope(rbln0–3)를 승계.
- TraceLab — population: 665,453행 / 8,058세션 / 도구 호출 743,819건 중 도구 재도착 555,136쌍. unit: s, token. source: 공개본 jsonl.gz.
- 회귀 점검: `full`이 33개 조건의 커밋된 `sim` 재사용률(차 ≤ 1e-9)과 표의 `sim` 재사용·비용 비를 재현, BASE에서 `fix_ref` = `full`. **99/99 통과.**
- 하지 못한 검증: `tests/`의 pytest와 `S07`(TASK68) 재생성은 실행하지 않았다 — 이 Mac에 pytest·numpy와 원시 run이 없다. 엔진 변경은 두 스위치가 꺼진 경로를 건드리지 않으며, 위 회귀가 그 경로(스위치 없음)의 33개 조건 재현을 확인한다.

## 결과

### 재도착 고정 대 완료 기반 ([arrival_ablation/ARRIVAL_ABLATION.md](arrival_ablation/ARRIVAL_ABLATION.md))

| 부하 영역 | 조건 | 재사용률 MAE: `full` / `fix_ref` / `fix_iso` | 비용 비 MAE: `full` / `fix_ref` / `fix_iso` |
|---|---|---|---|
| 대기열 거의 없음 (N ≤ 10) | 9 | 0.004 / 0.003 / 0.020 | 0.005 / 0.024 / 0.019 |
| 대기열 형성 (N ≥ 12) | 24 | 0.011 / 0.047 / 0.149 | 0.026 / 0.236 / 0.116 |
| 전체 | 33 | 0.009 / 0.035 / 0.114 | 0.020 / 0.178 / 0.090 |

- 최대 절대 오차(N ≥ 12): 재사용률 0.042 / 0.176 / 0.575, 비용 비 0.058 / 0.326 / 0.160.
- `fix_ref`의 N ≥ 12 예측 비용 비는 16개 조건 전부 0.983–1.002(관측 0.671–0.875).
- `fix_iso`는 BASE 재사용을 과소(N13 0.018 대 관측 0.419), 절감을 과대 예측하고 N = 20에서 batch 16 구성의 재사용을 0.016–0.022로 본다(관측 0.584–0.597).
- 구성 선택(예측 비용 비 최저, 후보 3개): 관측 최저와 일치한 N 수 `full` 10/11, `fix_ref` 5/11, `fix_iso` 6/11. 최대 격차 0.008 / 0.205(N12, BASE 선택) / 0.032.
- 점검(N18 r0, 평가 구간 120 s): 호출 수 BASE `full` 216, TUNED `full` 292, TUNED `fix_ref` 215. 세 경우 모두 step 시간 합 / 120 s ≈ 1.00. TUNED 평균 running 7.28(`full`) 대 4.82(`fix_ref`).

### 재도착 고정 대 완료 기반 — 보강 (2026-12-07)

NPU 주 예측기 설정([arrival_ablation/main/ARRIVAL_ABLATION.md](arrival_ablation/main/ARRIVAL_ABLATION.md)), BASE 제외 22개 조건, `full` / `fix_ref` / `fix_iso`:

| 부하 영역 | 조건 | 재사용률 MAE | 비용 비 MAE |
|---|---|---|---|
| N ≤ 10 | 6 | 0.004 / 0.003 / 0.008 | 0.005 / 0.024 / 0.019 |
| N ≥ 12 | 16 | 0.009 / 0.065 / 0.158 | 0.026 / 0.236 / 0.119 |

- 예측 호출 수 비(구성/BASE, N ≥ 12): `full` 1.11–1.50, `fix_ref` 0.995–1.003. 선택 일치 `full` 10/11, `fix_ref` 2/11, `fix_iso` 6/11.

GPU 17개 조건([arrival_ablation/gpu/ARRIVAL_ABLATION_GPU.md](arrival_ablation/gpu/ARRIVAL_ABLATION_GPU.md)), BASE 제외 11개 조건, `full` / `fix_ref`:

| 부하 영역 | 조건 | 요청 단위 재사용률 | token 단위 비율 | 비용 비 | turn ≥ 1 요청 수 비 (관측은 로그 계수) |
|---|---|---|---|---|---|
| N = 20·22·24 | 6 | 0.006 / 0.003 | 0.005 / 0.005 | 0.011 / 0.036 | 0.020 / 0.046 |
| N = 25·26·28 | 5 | 0.017 / 0.024 | 0.022 / 0.026 | 0.014 / 0.099 | 0.021 / 0.111 |

- 포화 조건의 관측 요청 수 비 1.10–1.13, `full` 1.07–1.10, `fix_ref` 0.99–1.00. 선택 일치 `full` 4/6(최대 격차 0.008), `fix_ref` 1/6(0.112).
- GPU에서는 `fix_ref`의 재사용률 오차가 `full`과 거의 같다. 차이는 요청 수 비와 비용 비에서 난다.

### TraceLab 문맥 증가 ([tracelab/CONTEXT_GROWTH.md](tracelab/CONTEXT_GROWTH.md))

| 양 | p10 | p50 | p90 | 평균 |
|---|---|---|---|---|
| W 도구 대기 [s] | 0.025 | 0.338 | 13.096 | 12.981 |
| G 문맥 증가 [token] | 144 | 727 | 4,367 | 1,815 |
| O 직전 출력 [token] | 45 | 246 | 1,259 | 566 |
| S 덧붙인 양 [token] | 39 | 207 | 3,186 | 1,249 |
| L 재도착 문맥 [token] | 43,334 | 130,348 | 319,262 | 166,830 |

- Spearman ρ(W, S): 전체 −0.027, claude +0.097, codex −0.139. 사용자별(쌍 ≥ 200, 45명) 중앙 −0.009, 범위 −0.415–0.286.
- W 구간별 S 중앙: < 0.1 s 149, 0.1–1 s 456, 1–5 s 174, 5–60 s 106, ≥ 60 s 270.
- S 상한 512: 쌍의 65.2 %가 이하, token 질량의 21.3 % 보존. `[8, 512]`로 자른 평균 ≈ 266 token.
- 제외: 문맥 축소 2,927, 사람 응답 도구 2,812, 다음 호출이 도구 결과로 시작하지 않음 11,918, 도구 없는 호출 69,997, round_index 불연속 13,988, 도구 시각 누락 617.

## 핵심 발견

0. **`class`(형태) / `stack`(값)** — (보강) 구성 변경의 절감이 평가 구간 호출 수의 증가로 나타난다는 것이 GPU 관측에서 확인된다: 포화 조건에서 로그로 센 turn ≥ 1 요청 수가 용량 확장 구성에서 BASE의 1.10–1.13배이고, 완료 기반 모형은 이를 0.021 오차로, 도착 고정 모형은 0.111 오차로 예측한다. 재사용률 쪽 차이는 기판에 따라 다르다 — slot·FIFO 기판(NPU)에서는 크고(0.065 대 0.009), block·LRU 기판(GPU)에서는 작다(0.024 대 0.017). 근거: 두 기판의 같은 정의 계산. 값은 각 stack·워크로드의 것.
1. **`class`** — 재도착 시각을 고정하면 저부하의 재사용률 예측은 완료 기반 모형과 같은 수준이지만(MAE 0.003 대 0.004), 대기열 영역에서는 재사용률·비용 비 오차가 커진다(0.047·0.236 대 0.011·0.026). `class`인 근거: 닫힌 세션 모집단에서 완료가 다음 도착을 정한다는 구조에서 나오며 특정 회수 규칙에 의존하지 않는다. 값은 이 stack·워크로드의 것(`stack`).
2. **`class`(형태) / `stack`(값)** — 한 구성의 도착 열을 다른 구성에 그대로 쓰면 호출당 비용 비가 1 근처로 예측된다. 정상 상태에서 장치가 평가 구간 내내 실행 중이라 절감이 유휴가 아니라 처리 호출 수 증가로 나타나는데, 도착 열을 고정하면 호출 수가 고정되기 때문이다(N18 한 plan: 216 → 292 대 215). 근거: 시뮬레이터 내부 집계 한 건의 점검이며 관측 로그로 확인한 것은 아니다.
3. **`universal`** — 공개 coding-agent trace에서 턴당 문맥 증가는 중앙 727 token이고 현재 워크로드의 segment 8 token은 실제 덧붙인 양의 p10(39)보다 작다. 도구 대기와 덧붙인 양의 순위 상관은 0에 가깝지만(−0.027) 구간별 중앙값은 단조가 아니다(0.1–1 s 구간이 최대). 자료 하나의 값이다.
4. **`universal`** — [TASK75](TASK75.md) D1의 "segment 분포의 근거 자료가 없다"는 전제는 공개본을 직접 읽으면 해소된다(`input_tokens_total`, `output_tokens`, 도구별 시각).

## 해석

- 관찰: 표의 오차와 선택 일치 수. 파생 해석: 저부하에서 고정 모형이 충분한 것은 구성 간 완료 시각 차가 도구 대기에 비해 작기 때문으로 보인다(검증하지 않음). [TASK68](TASK68.md)의 4 대 4와 같은 방향이다.
- `fix_ref`의 구성 선택은 예측 비 차가 1 % 안팎인 후보 사이의 선택이라 의미가 약하다.
- 발견 2는 이 저장소의 비용 지표(호출당 재구성 장치 시간)가 포화에 가까운 정상 상태에서 처리율의 역수에 가깝게 움직인다는 뜻이기도 하다(hypothesis, 관측 로그로 확인 필요).

## 확인되지 않은 사항

- `gpu-a6000`의 GTASK23–25는 main에 merge되지 않았고 INDEX·결과 색인·원고에 반영되지 않았다. merge 시점은 사용자 결정이다.

- GPU 조건의 같은 비교는 2026-12-07에 계산했다(위 보강). NPU의 관측 호출 수는 집계 표에 없어 대조하지 못했다.
- 관측 run에서 평가 구간 호출 수가 구성별로 예측만큼 다른지(원시 로그 필요, NPU 서버 사용 불가).
- 고정 모형의 다른 정의(예: 각 구성 자신의 평균 서비스 시간으로 만든 일정)는 계산하지 않았다.
- TraceLab의 codex 행에서 도구 결과가 다음 호출 입력으로 집계되는 방식의 차이(README 주의 사항)가 `S`에 주는 영향.
- 문맥 증가 워크로드의 예측 정확도와 사전 선택 — GPU 측정 전.

## 실패 / 무효 시도

- `--check-only` 첫 실행에서 비용 비 22건 불일치: 예측 비를 plan별 비의 중앙값으로 계산했기 때문이다. 선등록의 `ratio_to_base`(요청 수 가중 호출당 시간의 구성/BASE)로 고친 뒤 99/99. 본 계산 전의 수정이다.
- `.gitignore`의 `tracelab/`이 `docs/research/tracelab/`까지 무시해 `/tracelab/`으로 고쳤다.

## 연구 원칙에 미치는 영향

- 사후 계산도 정의·지표를 계산 전에 commit하고(`cd674de`) 회귀 대조를 붙인다.
- 요약 산출물에 필요한 field가 없을 때 원 공개본을 직접 확인한다(발견 4).

## 다음 작업

사용자 지시가 있을 때만 착수한다.

1. GPU 세션: 지시문 G-11 작업 A(선등록 측정)·B(재집계)·C(선택). 12/06 24:00까지 선등록 commit이 없으면 A를 접는다.
2. GPU 결과를 받아 원고 수정안의 `[GPU]` 자리를 채운다.
3. 원고 반영(사용자 소관).

## 재현 정보

- 시작 commit `9222d72`. 정의 고정 commit `cd674de`(2026-12-05 13:25:52 +0900) → 본 계산 13:25:56(뒤). 계산 시 HEAD = `cd674de`.
- 선등록 commit: 해당 없음(새 측정 없음). 위 정의 고정 commit은 사후 계산의 사전 고정이다.
- 입력: `experiments/npu/stage3/plans/main/`(plan 55개, `INDEX*.json`, `PREDICTIONS*.json`), `results/tables/P02·P03·P11·P13.csv`, `tracelab/syfi_coding_trace.jsonl.gz`(비추적, SHA256 위).
- 환경: macOS, Python 3.13.1, 표준 라이브러리만.
