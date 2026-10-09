# GTASK26 — 장시간 CUDA event 검사 교정 (G-11 작업 A)

## 상태

DONE

## 날짜

2026-10-09

## 목적

GPU 지시문 G-11 §2. G-10 B·C의 DIRECT 판정을 `NA`로 만든 겹침 검사를 시각 분해능을 반영하도록 고친다. 계측(exec 층)은 그대로 둔다. 고친 검사가 양자화만 있는 사례는 허용하고 실제 위반은 잡는지, 200 s를 넘는 긴 run에서 확인한다.

## 배경

- [GTASK24](GTASK24.md)·[GTASK25](GTASK25.md): `[GEXEC]`의 `s`는 process 첫 event 기준 `cudaEventElapsedTime`(float32 ms)이다. 131,072 ms(2¹⁷) 이후 float32 간격 0.015625 ms가 허용치 0.01 ms보다 커서, 120 lifecycle 모두 겹침 검사에 걸렸다.
- Advisor(G-11 §1): 선등록 `NA`는 유지한다. 사후 결과를 PASS로 승격하지 않는다. 이 실패는 prep + run 시간 자체가 무효라는 증거와 구분한다.
- [GTASK23](GTASK23.md)의 짧은 점검 run(60 s 창)은 2¹⁷ ms에 닿지 않았다.

## 시작 상태

- HEAD `d650610`(G-10 기록), branch `gpu-a6000`, 작업 트리 깨끗함, 원격 새 commit 없음
- site-packages `model_runner.py` SHA256 `60bcc2a50aaeef0d…`(관측 patch + exec 층, GTASK23 적용 상태와 일치). 이번 작업에서 바꾸지 않았다.
- GPU 0·1 모두 idle, 다른 작업 없음

## 수행 내용

1. 새 경로 `experiments/gpu/g11/`에 검사 모듈 `exec_check.py`를 만들었다. G-10 judge·verdict와 `exec_measure.py`는 바꾸지 않았다.
2. 합성 fixture 14건을 만들어 돌렸다(`test_exec_check.py`). 모두 통과했다.
3. G-10 lifecycle 120개(B 80, C 40)를 새 검사로 다시 분석하고, G-10 judge를 새 유효성으로 다시 계산했다(`audit_g10.py`, 개발 자료 감사).
4. 200 s 이상 개발 smoke를 1회 돌렸다(`run_smoke.sh`, `smoke_check.py`).

## 변경된 파일

- `experiments/gpu/g11/{exec_check.py, test_exec_check.py, audit_g10.py, make_smoke_plan.py, run_smoke.sh, smoke_check.py}`
- `experiments/gpu/g11/a_result/{fixtures.txt, audit_g10.json, smoke_check.json}`
- `docs/research/gpu/GTASK26.md`

## 실험 또는 검증 방법

### 오차 상한 유도

- 기록 값: `s = elapsed(ref, e0)`, `prep = elapsed(e0, e1)`, `run = elapsed(e1, e2)`. 각각 float32로 반올림되고 `%.4f`로 출력된다. event timer 분해능은 약 0.5 µs다.
- duration은 G-10과 같이 `prep + run`이다. `s`의 차로 duration을 다시 만들지 않는다. float32로 이미 잃은 정밀도는 float64로 바꿔도 돌아오지 않는다.
- 인접 step (prev, cur):
  - `end_prev = s_prev + prep_prev + run_prev`
  - `gap = end_prev − s_cur`
  - 참 구간은 stream 순서상 겹치지 않으므로 참 gap ≤ 0이다.
  - 관측 gap의 오차는 네 float32 값의 반올림(각 ≤ ½ ulp)과 timer·출력 오차(0.01 ms 여유) 합 이하다.
  - 따라서 `tau = 0.01 + ½(ulp32(s_prev) + ulp32(s_cur) + ulp32(prep_prev) + ulp32(run_prev))`이고, 위반은 `gap > tau`다.
  - 비유한값은 tau 계산 전에 거부한다.
- 범위 검사: Σ DIRECT − (s_last + prep_last + run_last − s_first) ≤ slack.
  - `slack = 0.01 + ½(ulp32(s_first) + ulp32(s_last) + ulp32(prep_last) + ulp32(run_last)) + Σ_step[½(ulp32(prep) + ulp32(run)) + 0.0011]`
  - 0.0011 ms는 step마다 timer 2 × 0.5 µs와 출력 2 × 0.05 µs다.
  - 큰 실제 겹침을 허용하도록 slack을 키우지 않았다. 이 값은 오차 전파에서 나온다.
- join 검사: `[GSTEP]` t ↔ `[GEXEC]` t를 1:1로 잇는다. 다음을 각각 따로 센다. dict가 같은 t를 조용히 덮어쓰지 않는다.
  - `[GEXEC]` t 중복·seq 중복, seq 역순
  - `[GSTEP]` t 중복
  - window step의 record 누락
  - 같은 t 후보가 둘 이상(ambiguous)
  - 비양수 prep·run, 해석 불가
- 누락을 가격 함수로 채우지 않는다. mixed step은 한 번만 센다(G-10 `window_steps` 그대로).

### 검증 자료

- 합성 fixture: 참 시각(float64)을 float32로 반올림하고 `%.4f`로 출력해 만들었다.
- 감사: `results/gpu/g10/{b,c}/chain_20261008T1232Z/` lifecycle 120개
- smoke: plan `g11smoke-n28`, 개발 seed 20265900, GPU_BASE, B와 같은 runner·서버 인자·계측(`--stream --exec-timing`). 평가창만 200 s로 늘렸다(B는 120 s). 비용 비는 계산하지 않았다.

## 결과

### 합성 fixture (14/14 PASS, `a_result/fixtures.txt`)

| 사례 | 기대 | 결과 |
|---|---|---|
| s < 2¹⁷(50 s 근처) | 위반 0 | PASS |
| 2¹⁷ 경계 통과(100–165 s) | tau 위반 0, 기존 0.01 ms 기준은 위반 있음 | PASS |
| 2¹⁸ 영역(270 s, 간격 0.03125 ms) | tau 위반 0 | PASS |
| 매우 짧은 prep·run(0.4·0.9 µs) | 위반·비양수 0 | PASS |
| 131,072 ms 반올림 경계 | 위반 0 | PASS |
| 실제 겹침 0.08 ms(130 s, 50 s) | 각 1건 검출, 무효 | PASS |
| t 중복 | `dup_t`·`ambiguous`, join 실패 | PASS |
| seq 중복, record 누락, 순서 뒤바뀜 | 각각 검출, join 실패 | PASS |
| run = 0, run = NaN | 비양수 1, 비유한 1, 무효 | PASS |
| duration 5 ms 부풀림 | 범위·겹침 검사에서 검출 | PASS |

### G-10 120 lifecycle 감사 (개발 자료, 판정 아님, `a_result/audit_g10.json`)

| | B 80 | C 40 |
|---|---|---|
| 기존 0.01 ms 기준 위반 (lifecycle당 범위) | 3,733 (16–89), 80/80 lifecycle | 1,317 (8–74), 40/40 |
| G-10 사후 규칙 0.01 + ulp32(s_cur) | 0 | 0 |
| **G-11 tau 위반** | **0** | **0** |
| 최대 gap / 최대 gap ÷ tau | 0.0146 ms / 0.570 | 0.0145 ms / 0.566 |
| join 오류·비양수·범위 실패 | 0 · 0 · 0 | 0 · 0 · 0 |
| Σ DIRECT / device 범위 최대 | 0.99977 | 0.99983 |
| 최대 s | 214,403 ms | 204,665 ms |

- DIRECT 합은 바뀌지 않았다. 감사 script가 lifecycle마다 G-10 `direct_per_turn_s`와 같음을 assert했다(120/120). **바뀐 것은 유효성 판정뿐이다.**
- G-10 judge를 G-11 유효성으로 다시 계산했다. 사용 lifecycle 40/40이 G-10 사후 진단과 같고, 모든 비가 소수 6자리까지 일치했다. B N28 R_DIRECT 0.895679, N25 0.875125, C SHORT 0.992714, LONG 0.877003.
- 이것은 개발 자료 감사다. G-10 선등록 `NA`(GTASK24 B, GTASK25 C4·C5)는 그대로다.

### 긴 smoke (PASS, `a_result/smoke_check.json`)

- 시간: 10:24:56–10:30:24 UTC, 검사 10:31:11. lifecycle 유효, preemption 0, 창 요청 715개.
- window: 8,819 step(decode 8,263, mixed 556, 폭 8 FULL decode 포함). s 범위는 2¹⁷ ms를 건너 200,000 ms 이상까지 간다.
  - join 8,819/8,819, 오류 0
  - tau 위반 0(기존 0.01 ms 기준 312건)
  - 최대 gap/tau 0.679, 범위 검사 통과
- process 전체: `[GSTEP]` 13,214 대 `[GEXEC]` 13,212. 차 2는 종료 시 아직 읽히지 않은 마지막 2 step이다(중간 누락 0). 최대 s 289,685 ms(2¹⁸ 영역 포함), tau 위반 0(0.01 ms 기준 344건).

## 핵심 발견

1. 기존 실패는 검사 허용치가 입력 양자화보다 작아서였다. 오차 전파 상한(tau)으로는 G-10 120 lifecycle과 290 s smoke 모두 위반이 0이다. 최대 gap은 tau의 0.57–0.68배다.
2. 같은 검사가 0.08 ms 실제 겹침, 중복·누락·역순·비유한·비양수, duration 부풀림은 검출한다.
3. DIRECT 값(prep + run)은 검사 교정으로 바뀌지 않는다. G-10 사후 비가 정확히 재현된다.

## 해석

- B의 새 확증(GTASK27)은 이 검사로 DIRECT 유효성을 판정할 수 있다. G-10 사후 규칙 0.01 + ulp32(s_cur)는 이번 자료에서 tau와 같은 결론을 냈다. 그러나 2¹⁸ 이후처럼 간격이 더 큰 영역에서는 prev 쪽 반올림을 빠뜨리므로 같다고 가정하지 않는다.

## 확인되지 않은 사항

- HW_ACTIVE는 여전히 `NA`다.
- smoke는 1회(개발)다. 장시간 정합성의 반복 근거는 GTASK27 본 측정의 검사 결과로 쌓인다.

## 실패 / 무효 시도

- smoke 첫 실행에서 백그라운드 분리 확인을 잘못했다(`setsid nohup … &` 직후 상태를 읽고 실패로 오판). 같은 run 디렉터리에 두 번째 실행을 띄워 서버 두 개가 같은 GPU에 올라갔다.
  - 두 실행 모두 받은 PID로 종료했다(pattern kill 아님).
  - 디렉터리는 `results/gpu/g11/smoke/20261009T1022Z.aborted_duplicate_launch`로 보존했다.
  - 새 디렉터리 `20261009T1024Z`에서 한 번만 다시 돌렸다. 중단된 실행의 자료는 쓰지 않는다.

## 연구 원칙에 미치는 영향

- G-10 선등록 판정과 verdict 파일은 덮어쓰지 않았다. 감사는 개발 자료로 표시했다.
- site-packages는 바꾸지 않았다. 계측 patch는 GTASK23 상태 그대로다.
- 새 규칙: 장시간 device 시각을 쓰는 검사는 입력 양자화(float32 ulp)와 출력 자릿수를 오차 전파로 tolerance에 넣고, 경계(2¹⁷, 2¹⁸ ms)를 지나는 긴 run으로 검증한다.

## 다음 작업

- [GTASK27](GTASK27.md): G-11 B 새 seed 확증(선등록 [G11_B_PREREG.md](G11_B_PREREG.md)).

## 재현 정보

```bash
env -u PYTHONPATH <venv>/python experiments/gpu/g11/test_exec_check.py
env -u PYTHONPATH <venv>/python experiments/gpu/g11/audit_g10.py \
  --b-run <abs>/results/gpu/g10/b/chain_20261008T1232Z --c-run <abs>/results/gpu/g10/c/chain_20261008T1232Z --out <json>
setsid -f bash -c "experiments/gpu/g11/run_smoke.sh <abs run dir> > <abs run dir>/outer.log 2>&1 < /dev/null"
```

- 측정은 개발 smoke 1회뿐이고 판정이 없으므로 선등록 대상이 아니다. smoke 시작 시 HEAD는 `d650610`이다(`start_commit.txt`).
- run dir(비추적): `results/gpu/g11/smoke/20261009T1024Z/`, 감사 원본 `results/gpu/g11/audit/`
- 환경: venv `/home/csdc/kyeom/envs/vllm-0.22.0`, `vllm 0.22.0`, `Qwen/Qwen3-4B@1cfa9a72…`, A6000 `GPU-4485e769-430a-430d-3383-b9c4ce92a175`, 관측 patch + exec 층
