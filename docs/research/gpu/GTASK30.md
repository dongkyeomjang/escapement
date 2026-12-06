# GTASK30 — 문맥 증가 워크로드 `CTXGROW`의 사전 선택 검증과 두 모형 사전 비교 (G-11(12/05) 작업 A·C, 작업 B 포함)

## 상태

PARTIAL — 필수 묶음 40 lifecycle 판정에서 재사용률(요청·token), 순위, 점유 분포 h, 선택 격차(두 N)가 `PASS`, **비용 비는 lo `PASS` / hi `FAIL`**(N30 POOL 기본 기준 초과 1 cell)이라 최종 `FAIL`, 작업 C는 `부분`이다. 기준은 측정 뒤 바꾸지 않았다. 원고 반영과 비용 비 hi FAIL의 해석은 Mac 세션·사용자 몫이다.

## 날짜

2026-12-06 (UTC; KST 12/06 23:38 – 12/07 05:xx)

## 목적

학위논문 심사 의견 항목 3·4에 대한 새 GPU 측정. 실제 세션 분포에서 뽑은 문맥 증가 워크로드에서 (1) 주 예측기의 요청·token 단위 재사용 예측 오차, (2) 측정 전에 기록한 추천 구성과 관측 최저 구성의 비용 격차, (3) 단순 용량 확장 대비 이득을 반복 변동과 함께 보이고, 항목 2를 위해 (4) 재도착 고정 모형(`fix_ref`)과 완료 기반 모형(`full`)의 예측을 **측정 전에** 함께 동결해 비교한다. 지시문 [THESIS_REVISION_GPU_DIRECTIVE.md](../THESIS_REVISION_GPU_DIRECTIVE.md).

## 배경

- [GTASK25](GTASK25.md)(G-10 C): 고정 512 token 도구 출력에서 재사용이 0.025–0.054 과대 예측됐다. `c_long` = 2.1078e-4 ms/token, 구성 3,617/4,379 block.
- [GTASK24](GTASK24.md): DIRECT_EXEC 겹침 검사 0.01 ms가 float32 간격에 걸려 `NA` → 이번에는 측정 전에 보정 규칙(0.01 ms + float32 간격)을 선등록했다.
- 이름 충돌: 이 branch에는 10/09 지시문 "G-11"(GTASK26–29)이 이미 있다. 이번 12/05 지시문 작업은 GTASK30, 파일 접두어 `G11R`/`g11r`를 쓴다([G11_STATUS.md](G11_STATUS.md)). 10/09의 수정 시간 모형은 주 예측기에 넣지 않았다(지시문 §1.5).

## 시작 상태

- branch `gpu-a6000`, `c39fa26`(origin/main merge) 이후. parity `tests/gpu_sim_parity.py` 44 cell 차이 0, `tests/gpu_ctx_parity.py` 0.
- GPU: 준비 중 다른 사용자의 `train_lora_b1.py`가 GPU 0·1을 점유 → 건드리지 않고 기다림 → 종료 확인 뒤 측정 시작.
- 무인 실행(supervisor `tools/unattended_agent.sh`, `--allow-push gpu-a6000`). 호출 1: 준비·작업 B·선등록·측정 시작. 호출 2: 판정 확인·보고 표·이 기록.

## 수행 내용

1. **작업 B**(post_hoc, 측정 0): 기존 GPU 로그 145 lifecycle 재집계 → [G11R_B_REAGG.md](G11R_B_REAGG.md)(commit `698790f`). 예측 재계산 314/314 정확 일치.
2. **plan·예측·선등록**: `cg_plan.py`로 plan 20개(N24·N30 × r0–9), `predict_cg.py`로 N scan(10–40)·Δ 규칙(762 → 500)·두 모형 예측·추천, `judge_cg.py`, `run_cg.sh`, 순서표 → [G11R_CTXGROW_PREREG.md](G11R_CTXGROW_PREREG.md) commit `a541581`(15:15:32 UTC).
3. **측정**: driver `run_cg.sh`(setsid nohup) 15:15:52 시작 → 필수 40 → 판정 자동 commit `8e60b86`(17:48) → 추가 30 → 자동 commit `2435a9b`(19:44), 둘 다 push. 재실행 0.
4. **보고 표**: `report_cg.py`(post_hoc 집계, 판정 JSON 합계와 assert로 대조) → [G11R_CTXGROW_RESULT.md](G11R_CTXGROW_RESULT.md), CSV 3개(commit `3c73b33`).

## 변경된 파일

- 선등록 `a541581`과 그 앞 초안 commit(`6744185`, `705e053`): `experiments/gpu/g11r/{cg_plan.py, predict_cg.py, judge_cg.py, run_cg.sh, make_order_cg.py, plans/*, pred_log/*}`, `experiments/gpu/multiturn/configs.py`(`CG_*`), `docs/research/gpu/G11R_CTXGROW_PREREG.md`
- 작업 B `698790f`: `experiments/gpu/g11r/b/*`, `docs/research/gpu/G11R_B_*`
- 자동 commit: `experiments/gpu/g11r/result/verdict_{required,extra}.json`
- 보고 `3c73b33`: `experiments/gpu/g11r/report_cg.py`, `experiments/gpu/g11r/result/report_cg.json`, `docs/research/gpu/G11R_CTXGROW_{CELLS,TURNS,REPLICATES}.csv`
- 이 기록 commit: `docs/research/gpu/{GTASK30.md, G11R_CTXGROW_RESULT.md, GPU_INDEX.md, G11_STATUS.md}`

## 실험 또는 검증 방법

- 워크로드 `CTXGROW`: GTASK09/11/20 법칙에서 이후 turn segment만 TraceLab 대기 구간별 역 CDF 추출 후 `[8, 512]`로 자름. 최대 문맥 법칙 7,232(관측 plan 최대 5,689–6,399). seed `20271200 + 20·N + r`.
- 구성(server 인자, compile 없음): BASE 3,617 / POOL 4,117 / POOL+GRID 4,117 + (1,5,7,8,16) / POOL2 4,617 block, `max_num_seqs` 8, budget 2,048.
- 부하: N24(BASE 예측 0.835/0.836), N30(0.511/0.504). 모두 사전 분류 `queue`.
- 반복: 필수 4 구성 × 2 N × r0–4 = 40(같은 plan을 네 구성이 공유), 추가 POOL2·POOL·BASE × 2 N × r5–9 = 30.
- 관측: `gpu_mt_runner.py --stream --exec-timing`, 평가 창 120 s, 측정 카드 `GPU-4485e769…`. Population: 평가 창 안 turn ≥ 1 요청(재사용), 평가 창 안 전체 요청(호출 수), 단위 요청·token·ms, source = client `cached_tokens`·서버 `[GSTEP]`/`[GEXEC]`, device scope = 단일 A6000.
- 판정: 선등록 §6(GPU 선등록 개정 1 §5.1·5.2·5.3·5.6, 선택 격차 ≤ 0.01, 이득 구간 표지, 작업 C §6.1). 비용 비 참조 = DIRECT(보정 겹침 규칙), RECON 병기.

## 결과

상세 표는 [G11R_CTXGROW_RESULT.md](G11R_CTXGROW_RESULT.md). 요약(필수 묶음 판정):

| 항목 | 결과 |
|---|---|
| 유효성 | 70/70 유효, preemption 0, 재실행 0. DIRECT 보정 규칙 70/70 유효, G-10 원 규칙 0/70(`NA`) |
| 재사용률 (요청) | **PASS** — 8/8 ≤ 0.10, 평균 오차 +0.013 / +0.014, MAE 0.016 / 0.014 (영 0.101), 최대 +0.068(N30 BASE) |
| 재사용 비율 (token) | **PASS** — 8/8, 평균 +0.021 / +0.019, MAE 0.022 / 0.021 (영 0.168) |
| 비용 비 | **FAIL** — lo PASS(기본 6/6, 강화 6/6, skill), hi 기본 5/6(N30 POOL 예측 0.850 대 관측 DIRECT 0.888) |
| 순위 | **PASS** (두 N, DIRECT·RECON lo·hi) |
| 점유 분포 h | **PASS** (TVD 중앙 0.051, 최대 0.054) |
| 선택 격차 | **PASS** 두 N — 추천 `POOL2` = 관측 최저 `POOL2`, 격차 0.0. 관측 비 N24 0.963, N30 0.817 |
| 이득 `POOL2/POOL` | N24 0.985 [0.982, 0.992], N30 0.928 [0.846, 0.974] → 둘 다 `이점 확인` |
| 이득 `POOL+GRID/POOL` | N24 1.000 [0.992, 1.008] `동률 또는 INCONCLUSIVE`, N30 0.996 [0.968, 0.9996] `이점 확인` |
| 부하 영역 | 8/8 일치(`queue`) |
| 작업 C | **`부분`** — 호출 수 비 Σ\|오차\| `full` 0.138 대 `fix_ref` 0.631(충족), 요청 재사용 0.046 대 0.076(불충족) |

## 핵심 발견

1. **stack** — 실제 세션 분포에서 뽑은 문맥 증가(이후 segment 평균 255–273 token)에서 주 예측기의 요청 단위 재사용 과대 예측은 평균 +0.013으로, 같은 N24·같은 BASE pool에서 고정 8 token(+0.002)과 고정 512 token(+0.050) 사이다(관찰; 짝 비교 아님). 값은 이 GPU·vLLM 0.22.0·Qwen3-4B 인스턴스의 것이다.
2. **stack** — token 단위 오차는 요청 단위보다 평균 약 0.007 크고(+0.021 대 +0.013), 포화 N30에서 더 크다. N24에서는 turn(문맥 1,620 → 4,000)에 따른 오차 증가가 없다.
3. **class** — 측정 전 추천(`full`: 두 N 모두 `POOL2`)이 관측 최저와 일치해 선택 격차 0이었다. 반면 재도착 시각을 고정한 `fix_ref`는 모든 후보의 비용을 1 % 이내로 보아 `BASE`를 추천했고, 그 추천의 관측 격차는 3.9 %(N24)·22.4 %(N30)였다. 근거(class인 이유): 대기열이 있는 부하에서 용량 확장의 이득은 재사용 증가 → 처리 시간 감소 → 더 이른 재도착 → 처리량 증가의 되먹임으로 나오는데, 도착 열을 고정하면 이 되먹임이 설계상 사라진다. 이 기전은 특정 구현이 아니라 폐쇄 루프 부하의 성질이다.
4. **class** — 작업 C에서 두 모형의 차이는 처리량(평가 구간 호출 수의 비)에서 크고(관측 1.04–1.22, `fix_ref` ≈ 1), 요청 단위 재사용률에서는 작다(Σ 0.046 대 0.076). 근거: 재사용률은 재도착 간격 분포에 주로 의존하고 그 분포는 고정 도착 열에서도 거의 같지만, 호출 수는 도착 열 자체다. 크기는 이 인스턴스의 값(`stack`)이다.
5. **stack** — 비용 비의 hi FAIL은 N30 POOL 한 cell에서 관측 DIRECT 비가 예측보다 1에 가까운 쪽(0.888 대 0.850)이다. G-10 C·GTASK24에서 본 "DIRECT 비가 가격 비보다 1에 가깝다"는 경향과 같은 방향이며, 선등록 §8에서 위험으로 예측했다.
6. **universal** — DIRECT_EXEC 겹침 검사의 보정 규칙(0.01 ms + float32 간격)을 측정 전에 선등록해 70/70 lifecycle이 DIRECT 판정에 쓰였다. 원 규칙으로는 70/70이 걸렸다(GTASK24 진단의 재확인).

## 해석

- 심사 의견 4(사전 선택의 실효성): 이 부하·후보 집합에서는 측정 전 추천이 관측 최저와 같았고, 단순 용량 확장(POOL) 대비 추천(POOL2)의 이득이 두 N 모두 구간 상한 < 1로 확인됐다. 다만 §3.3이 우려한 대로 추천은 "가장 큰 pool"이라 선택 자체는 자명한 쪽이었다. 비자명한 부분은 모형이 이득의 크기(N30 약 7 %, N24 약 1.5–2 %)를 맞혔는지인데, N30은 예측이 관측 구간 안, N24 r0–4는 예측이 조금 컸다(10 replicate에서는 구간 안).
- 심사 의견 2(두 모형): "평균 점유 정보만으로" 재사용률은 비슷하게 예측되지만 처리량과 그에 따른 구성 선택은 완료 기반 계산이 있어야 맞는다. 이것은 파생 해석이며 판정은 `부분`이다.
- `POOL+GRID/POOL` N30의 `이점 확인`은 중앙 0.4 % 이득이고 구간 상한이 0.9996이라, 원고에서 "격자 변경의 효과가 있다"로 쓰기에는 약하다(관찰을 그대로 보고).

## 확인되지 않은 사항

- 실제 세션 문맥(중앙 130k token)에서의 거동: 이 시스템 상한(8,192)과 segment 상한(512) 때문에 덧붙는 token 질량의 21.3 %만 재현했다. 외삽하지 않는다.
- turn별 오차 추세의 유의성: 선등록하지 않았다.
- N30 POOL hi 예측과 DIRECT의 차이 원인(prefill context 비용 누락 추정, GTASK28)은 이번 작업 범위 밖이다(지시문 §1.5: 새 함수 형태를 넣지 않음).
- 기존 GPU 17 cell의 두 모형 사후 계산은 Mac 세션 몫이다(지시문 §5.6).

## 실패 / 무효 시도

- 무효 lifecycle 없음. 비용 비 hi `FAIL`은 측정 실패가 아니라 판정 결과다.
- **판정 script 결함(추가 묶음, 보고용)**: `judge_cg.py --bundle extra`의 작업 C가 POOL+GRID(r0–4) 호출 수를 BASE(r0–9)와 나눠 호출 수 비 0.528 / 0.565를 내고 `구별되지 않음`을 출력했다. 측정 뒤라 script·판정 JSON은 고치지 않았다. 같은 replicate로 맞춘 사후 재계산은 `부분`(필수 묶음 판정과 같음). 공식 판정은 필수 묶음 `부분`이다.
- 선등록 전 개정 2건(scan 범위 10–26 → 10–40, `cycle_s` 기준 구성 고정)은 측정 자료를 보기 전이다(선등록 §10).

## 연구 원칙에 미치는 영향

- 원칙 16: 선등록 `a541581`(15:15:32 UTC) → 측정 시작 15:15:52 UTC. 측정 뒤 기준·예측·driver 변경 0. 판정 결함은 고치지 않고 사후 값과 나란히 보고했다.
- 원칙 14: preemption 0 확인, 관측 불가 값(G-10 원 규칙 DIRECT)은 `NA`/null로 두었다.
- 앞으로 추가 묶음처럼 구성마다 replicate 수가 다른 집계에서는 비의 분자·분모 replicate 집합을 맞추는 것을 판정 script 점검 항목에 넣는다.

## 다음 작업

- Mac 세션: 결과를 `docs/research/INDEX.md`·원고에 반영(이 branch는 `docs/research/INDEX.md`를 고치지 않는다), 기존 GPU 17 cell의 두 모형 사후 계산.
- 사용자 결정: 비용 비 hi FAIL(N30 POOL 1 cell)의 원고 서술. 새 측정은 지시 없이 하지 않는다.

## 재현 정보

- **선등록 commit `a541581c74c50a93c944dfd0ac2f458264dfa3d9`(2026-12-06 15:15:32 UTC) → 측정 시작 15:15:52 UTC**(`start.txt`, `start_commit.txt` = `a541581`). 필수 판정 자동 commit `8e60b86`(17:48:26), 추가 `2435a9b`(19:44:58). 보고 집계 `3c73b33`.
- driver: `bash experiments/gpu/g11r/run_cg.sh`(ALLOW_PUSH=1, `setsid nohup`), run dir(비추적) `results/gpu/g11r/ctxgrow_20261206T1515Z/`, GPU 점유 기록 `results/gpu/g11r/ctxgrow_20261206T1515Z.gpumon.log`.
- 보고 표: `python3 experiments/gpu/g11r/report_cg.py --run-dir $PWD/results/gpu/g11r/ctxgrow_20261206T1515Z --out-json $PWD/experiments/gpu/g11r/result/report_cg.json --csv-dir $PWD/docs/research/gpu`(Python 3.10.12에서 실행, 판정 JSON 합계와 assert 일치).
- 판정 SHA256: `verdict_required.json` `d9ed080faad6d176e9533b77bf3232b6af298ccd282804380653620c5ed9ce69`, `verdict_extra.json` `9c76ffaaef8461408669586330fe7afbeba3926c3c7d1b483f2c12e571bfd59c`, `report_cg.json` `43a7c05b0b780eaee71caee0b913a4d612c10cf468c6811e20d7131ab0bfad79`([G11R_CTXGROW_RESULT.md](G11R_CTXGROW_RESULT.md) §8). 예측·선택·plan SHA256은 선등록 §9.
- 환경: `vllm 0.22.0`(`/home/csdc/kyeom/envs/vllm-0.22.0`), `Qwen/Qwen3-4B`(bfloat16, seed 20260929), 측정 카드 `GPU-4485e769-430a-430d-3383-b9c4ce92a175`, observation patch `state: patched`(scheduler `6054015f…`, model_runner `60bcc2a5…`, exec 층 present). bootstrap seed 20271250, 순서 seed 20271260. lifecycle별 provenance는 run dir의 `provenance.json`·`lifecycle.json`(runner commit `0ace598`, dirty 0).
