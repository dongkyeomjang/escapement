# G-11 (2026-12-05 지시문, 학위논문 심사 의견 대응) 무인 실행 상태

지시문: [THESIS_REVISION_GPU_DIRECTIVE.md](../THESIS_REVISION_GPU_DIRECTIVE.md). 형식: 단계마다 사람이 읽는 한 줄 + 기계가 읽는 `STATE:` 줄. 마지막 `STATE:`/`DRIVER_PID:` 줄이 현재 값이다.

## 이름 충돌 주의 (호출 1에서 발견)

- 이 branch에는 이미 **2026-10-09의 GPU 지시문 "G-11"** 묶음이 있다: [GTASK26](GTASK26.md)(장시간 CUDA event 검사 교정), [GTASK27](GTASK27.md)(B 새 seed), [GTASK28](GTASK28.md)(D 긴 prefix prefill), GTASK29(C 새 확증, 측정·판정 자동 commit `3cbec2f`까지, 기록 미작성). 파일 `G11_B/C/D_PREREG.md`, `experiments/gpu/g11/`가 그것이다. 이 33개 local commit은 호출 1 시작 시 `origin/gpu-a6000`에 없었다(Mac 세션이 못 본 이유).
- 12/05 지시문은 "GTASK26부터"라고 했지만 GTASK26–28은 이미 있고 GTASK29는 10/09 C 기록용으로 예약돼 있다. **규칙: 다음 빈 번호를 쓴다 → 이번 작업은 GTASK30부터.** 파일·디렉터리는 10/09 것과 섞이지 않게 `CTXGROW`/`g11r` 접두어를 쓴다(`experiments/gpu/g11r/`, `docs/research/gpu/G11R_*`).
- 10/09 G-11이 만든 수정 시간 모형(γ·Σq·L, GTASK28·29)은 12/05 지시문 §1.5("새 함수 형태를 넣지 않는다")에 따라 **주 예측기에 넣지 않는다.** 주 예측기는 지시문대로 GTASK25와 같은 `c_long`이다.

## 진행 기록

- 2026-12-06 14:38 UTC (23:38 KST) | 호출 1 | merge 확인: `c39fa26`(origin/main → gpu-a6000) 이미 존재, 충돌 없음 | parity: `tests/gpu_sim_parity.py` 44 cell 차이 0 PASS, `tests/gpu_ctx_parity.py` PASS 0 (Python 3.12.13, `git archive HEAD` 사본) | GPU 0·1 유휴 확인 | 다음: 작업 B(기존 로그 재집계) 시작, 병행해 CTXGROW plan 생성
STATE: PREP merge·parity 완료, 다음 작업 B + CTXGROW plan
- 2026-12-06 15:05 UTC (12/07 00:05 KST) | 호출 1 | 작업 B는 호출 1 안의 하위 agent가 진행 중(산출 예정 `docs/research/gpu/G11R_B_REAGG.md`·`G11R_B_*.csv`, `experiments/gpu/g11r/b/`; 호출이 죽으면 미완으로 보고 다시 시작) | CTXGROW plan 생성기 `experiments/gpu/g11r/cg_plan.py`, 예측 script `experiments/gpu/g11r/predict_cg.py` 작성(규칙은 docstring), 실행 중(N scan 10–26, Δ = 762 → 실패 시 대체 Δ 순서, 산출 `experiments/gpu/g11r/plans/`, `pred_log/`) | 다음: 예측 결과 확인 → judge·driver·순서표 → 선등록 문서 → 선등록 commit
STATE: PREP plan·예측 script 실행 중, 다음 judge·driver·선등록
- 2026-12-06 14:50 UTC (23:50 KST) | 호출 1 | **GPU 점유 발견**: 이 저장소와 무관한 `train_lora_b1.py`(pid 667499 → GPU 0 `4485e769…` 22.9 GiB, pid 667500 → GPU 1, 둘 다 util 100 %, 14:38:16 UTC 시작)가 돌고 있다. 건드리지 않는다. 선등록 준비(CPU 전용)는 계속하고, 측정 시작 직전에 다시 확인해 여전히 쓰고 있으면 지시문 §2.2에 따라 `STOPPED`로 끝낸다 | 판정 `judge_cg.py`, driver `run_cg.sh`, 순서 `make_order_cg.py` 작성, `configs.py`에 `CG_*` 구성 추가 | 다음: 예측 결과 → 순서표 → 선등록 문서·commit
STATE: PREP 예측 계산 중, GPU는 다른 작업이 점유 중(측정 전 재확인)
- 2026-12-06 15:05 UTC (12/07 00:05 KST) | 호출 1 | **작업 B 완료**(post_hoc): [G11R_B_REAGG.md](G11R_B_REAGG.md) + `G11R_B_*.csv` 5개, script `experiments/gpu/g11r/b/`. 145 lifecycle, 예측 재계산 314/314 정확 일치 | 작업 A: 첫 N scan(10–26)에서 BASE 재사용 ≥ 0.83이라 포화 쪽 N 없음 → 측정 전 scan 범위를 10–40으로 넓히고 cycle_s 규칙을 Δ와 무관하게(4,379 block, G10 C와 같음) 고정해 재실행 중 | 다음: 예측 결과 → 순서표 → 선등록
STATE: PREP 작업 B 완료, 작업 A 예측 재실행 중
- 2026-12-06 15:30 UTC (12/07 00:30 KST) | 호출 1 | **선등록** [G11R_CTXGROW_PREREG.md](G11R_CTXGROW_PREREG.md) + plan 20·예측·추천·순서·judge·driver를 한 commit으로(이 줄이 든 commit). 한 화면 요약:
  - 후보: BASE 3,617 / POOL 4,117 (Δ = 500; 762는 N24 POOL 0.908 > 0.9로 규칙상 탈락) / POOL+GRID 4,117 + 격자 (1,5,7,8,16) / POOL2 4,617. max_num_seqs 8
  - N: N_A = 24(BASE 예측 0.835/0.836), N_S = 30(0.511/0.504). scan 범위를 측정 전 10–26 → 10–40으로 넓힘(10–26에 포화 N 없음). 모든 cell 사전 분류 `queue`(대기열 7–13)
  - 추천: `full` → 두 N 모두 **POOL2**(예측 비 N24 0.950, N30 0.822; 1 % 이내 다른 후보 없음). `fix_ref` → 두 N 모두 **BASE**(모든 후보 1 % 이내)
  - 예측 요약: 요청 재사용 N24 0.835–0.921, N30 0.504–0.879; R_PRED N24 0.95–0.98, N30 0.80–0.88; 호출 수 비 `full` 1.02–1.17 대 `fix_ref` ≈ 1
  - lifecycle: 필수 40 + 추가 30(POOL2·POOL·BASE r5–r9, 두 N) = 70, 예상 약 4.5–5 h
STATE: PREREG_DONE 선등록 commit 완료, 측정 시작 전(GPU 확인 필요)
- 2026-12-06 15:20 UTC (12/07 00:20 KST) | 호출 1 | GPU 재확인: 다른 작업(`train_lora_b1.py`) 종료, GPU 0·1 비어 있음 → **측정 시작** 2026-12-06T15:15:52Z(선등록 commit `a541581` 15:15:37Z 이후, push 확인). driver `experiments/gpu/g11r/run_cg.sh`(ALLOW_PUSH=1, setsid nohup), run dir `/home/csdc/kyeom/Project/escapement/results/gpu/g11r/ctxgrow_20261206T1515Z`(비추적), GPU 점유 기록 `/home/csdc/kyeom/Project/escapement/results/gpu/g11r/ctxgrow_20261206T1515Z.gpumon.log`(30 s마다 nvidia-smi, 기록만). 첫 lifecycle `n30.CG_POOL2.r0` 서버 기동·[GSTEP]/[GEXEC] 확인 | 예상: 필수 40 끝 약 18:00 UTC(03:00 KST) → `result/verdict_required.json` 자동 commit·push, 추가 30 끝 약 20:15 UTC(05:15 KST) → `result/verdict_extra.json` | 다음 호출: driver 종료 확인 → 두 판정 commit 확인(STATE: JUDGED) → 보고 표(지시문 §3.8: cell별·N별 선택표·turn별·판정 요약, 작업 C 표), GTASK30 기록, `GPU_INDEX.md` 갱신(STATE: REPORTING → DONE). INVALID·재실행은 driver가 처리, 판정 기준·예측·driver는 고치지 않는다
STATE: MEASURING driver 실행 중 (필수 40 + 추가 30 lifecycle)
DRIVER_PID: 679099
- 2026-12-06 19:47 UTC (12/07 04:47 KST) | 호출 2 | driver(pid 679099) 종료 확인: 70/70 lifecycle rc=0, 재실행 0(`retry_*.txt` 비어 있음). 판정 자동 commit 확인 — 필수 `8e60b86`(17:48 UTC, `experiments/gpu/g11r/result/verdict_required.json`), 추가 `2435a9b`(19:44 UTC, `verdict_extra.json`), 둘 다 judge rc=0, `origin/gpu-a6000` push 확인 | 다음: 보고 표(§3.8, `docs/research/gpu/G11R_CTXGROW_RESULT.md`), GTASK30, `GPU_INDEX.md`
STATE: JUDGED 두 판정 commit 확인, 다음 보고 표·GTASK30·GPU_INDEX
- 2026-12-06 20:05 UTC (12/07 05:05 KST) | 호출 2 | 보고 표 집계 script `experiments/gpu/g11r/report_cg.py`(post_hoc 표 조립, 판정 재계산 없음; 관측 합계가 판정 JSON과 같은지 assert) 실행 → `experiments/gpu/g11r/result/report_cg.json`, `docs/research/gpu/G11R_CTXGROW_{CELLS,TURNS,REPLICATES}.csv` | 발견: 추가 묶음 판정의 작업 C 값이 POOL+GRID(r0–4) 호출 수를 BASE(r0–9)와 나눠 0.53이 됨(판정 script 결함, 판정은 고치지 않음) → 같은 replicate로 맞춘 사후 재계산 `부분`(필수 묶음 판정과 같음) | 다음: `G11R_CTXGROW_RESULT.md`, GTASK30, `GPU_INDEX.md`
STATE: REPORTING 표 집계 완료, 다음 결과 문서·GTASK30·GPU_INDEX
- 2026-12-06 20:30 UTC (12/07 05:30 KST) | 호출 2 | **완료**: 결과 문서 [G11R_CTXGROW_RESULT.md](G11R_CTXGROW_RESULT.md)(§3.8 표 1–5, 작업 C 표), 기록 [GTASK30](GTASK30.md)(PARTIAL), `GPU_INDEX.md` 갱신. 필수 묶음 판정 요약: 재사용 요청·token PASS, 비용 비 lo PASS / hi FAIL(N30 POOL 1 cell), 순위·h PASS, 선택 격차 PASS(두 N, 추천 POOL2 = 관측 최저), `POOL2/POOL` 이점 확인(두 N), 작업 C `부분` | 남은 일(이 supervisor 밖): Mac 세션 반영(`docs/research/INDEX.md`·원고·기존 17 cell 사후 계산), 비용 비 hi FAIL 서술에 대한 사용자 결정
STATE: DONE
