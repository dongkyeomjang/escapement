# G-11 작업 D — 긴 prefix의 prefill / mixed step 비용 통제 실험 선등록

작성: 2026-10-09. GPU 지시문 G-11 §4. 기록 TASK는 [GTASK28](GTASK28.md)다. **이 문서, 격자·순서, runner, 분석 script, driver, manifest를 측정 전에 commit한다.** 개발·통제 실험이며 multi-turn blind 검증이 아니다.

## 1. 질문과 입력 제한

- 가설(GTASK25 사후 진단): 재사용된 긴 prefix 위에서 새 query를 계산하는 prefill(mixed) step의 실행시간은 prefix 길이 L에 따라 늘어난다. 원고의 가격 함수(prefill token 수만 씀)에는 이 항이 없다.
- GTASK25에서 얻은 사후 배율(예: "약 28 ms를 더하면 맞는다")은 입력으로 쓰지 않는다. 적합은 이 통제 자료만 쓴다.

## 2. 격자와 실행

| 축 | 값 |
|---|---|
| 재사용 prefix 길이 L | 0, 1,536, 3,584, 5,632 token |
| 새 query 길이 q | 128, 512, 1,024 token |
| 함께 실행되는 decode 수 d | 0, 4, 7 |
| 독립 server lifecycle | 3회. lifecycle마다 36 cell 전체를 고정 shuffle 순서로 1회씩 돈다 |

- 36 cell. L·q는 16의 배수, q + d ≤ 2,048(budget), L + q ≤ 8,192(`--max-model-len`). 순서 `g11/d_order.json`(seed 20265460). prompt seed는 20265400 + 100,000·life + 1,000·position이다. **lifecycle 2는 사전에 정한 holdout**이다.
- server: B와 같은 인자(`max_num_seqs` 8, budget 2,048, 격자 (1,2,4,8,16), 관측 patch + exec 층, KV events)에 KV pool **4,400 block**을 고정한다. `VLLM_SERVER_DEV_MODE=1`은 `/reset_prefix_cache`를 쓰려고 D 서버에만 둔다.
  - pool 상한 계산: decode 7 × ⌈(2,880 + 1,024)/16⌉ = 1,708, prefix ⌈5,632/16⌉ = 352, probe 새 block ≤ 65, null 1 → 최대 동시 예약 2,126 < 4,400. preemption은 구조적으로 불가다.
  - pool 크기는 결과에 맞춰 바꾸지 않는다.
- cell 절차(`g11/d_run.py`):
  1. 실행 중 요청 0을 확인하고 `POST /reset_prefix_cache`를 보낸다. 서버 로그 "Successfully reset prefix cache"로 확인한다(cell마다 초기화하고, 이전 cell의 prefix를 누적 보유하지 않는다).
  2. prime: prefix(L) 요청 1개, `max_tokens` 1(L = 0이면 생략).
  3. decode d개를 시작한다. 각자 고유 prompt 2,880 token, `ignore_eos`, `max_tokens` 1,024, streaming. 첫 token이 온 뒤 다음 단계로 간다. prefix와 decode 문맥은 서로 다른 내용이다.
  4. probe 23개를 순차로 보낸다(준비 3 + 측정 20). prompt = prefix(L) + 고유 q token, `max_tokens` 1. client는 송신·수신 시각, `cached_tokens`, 송신 시점의 decode 수신 token 수(Σ L_decode = Σ(2,880 + 받은 수))를 기록한다.
  5. decode stream을 닫아 서버에서 abort시킨다. running·waiting 0을 확인한다.
- 반복 단위는 lifecycle 3개다. step 20개를 독립 run 20개로 해석하지 않는다.

## 3. 관측·도달 판정 (요청값과 실제값을 함께 기록)

- probe의 step: probe [송신, 수신] 시각 안에 시작한 `[GSTEP]` 중 max query > 1인 줄. 정확히 1개여야 한다.
  - 실제 decode 수 d_obs = reqs − 1, 실제 scheduled prefill p_obs = toks − d_obs
  - 순수 prefill ⇔ d_obs = 0. mode(FULL / PIECEWISE / NONE)도 기록한다.
  - DIRECT = 연결된 `[GEXEC]`의 prep + run. lifecycle 전체 step에 G-11 검사([GTASK26](GTASK26.md))를 적용한다.
- 캐시 상태 확인: 서버 `[GPFX] LOOKUP` hit = L(응답 id 접두로 대응)과 client `cached_tokens` = L을 둘 다 본다. vLLM은 hit 0일 때 `cached_tokens` field를 빼므로, L = 0에서는 field 없음(None)을 허용한다. 이것을 0으로 기록하지 않는다.
- cell 도달: 측정 probe 중 (step 1개, LOOKUP hit = L, client 확인, p_obs = q, d_obs = d)인 것이 20개.
  - 아니면 `NOT_REACHED`로 따로 적고 제외 목록에 남긴다.
  - 순수 prefill 결과를 mixed 결과라 쓰지 않는다. 실제 hit 길이가 목표와 다르면 그 probe는 도달에서 빠지고 따로 집계된다.
- decode 통제: 같은 cell 안(decode 준비 ~ probe 끝)에서 max query 1, reqs = d인 decode-only step이다. 같은 decode 문맥을 쓴다.
  - 비교 대상은 GTASK25 F1 `t = a(n) + c_long·ΣL`(c_long = 2.1078 × 10⁻⁴ ms/token, a(n)은 `ctx_long_result`)이다. Σ L_decode는 client 수신 수로 추정한다(±d token).
- lifecycle 유효: `Lifecycle.valid()`, preemption 0, truncation 0, 서버 idle 확인, 카드 UUID. INVALID lifecycle은 원본을 보존하고 같은 order로 1회 재실행한다.

- 개발 시험(선등록 전, 판정에 쓰지 않음): `results/gpu/g11/d_dev/20261009T1153Z/`, life 9·8, cell L5632q1024d7·L0q128d0·L3584q512d4·L1536q128d7.
  - 첫 시도는 `/reset_prefix_cache`의 빈 응답을 JSON으로 읽다 실패했다 → 전용 호출로 고쳤다.
  - 결과: probe마다 step 1개, 실제 d·q 일치, mode NONE, 리셋 3/3 확인, exec 검사 오류 0, decode 통제 대 F1 +1.2–1.4 %.
  - L = 0의 `cached_tokens` 없음을 보고 LOOKUP hit 대조를 추가했다.

## 4. 분석 (`g11/d_analyze.py`, 1회)

1. cell × lifecycle별 DIRECT 중앙값·IQR과 실제 L·q·d·mode·ΣL_decode 표, lifecycle별 산포.
2. **H_L 판정(지지 규칙 고정)**:
   - (q, d) 9개 그룹 각각에서, 4 L cell이 3 lifecycle 모두 도달했을 때 lifecycle별로 cell 중앙값을 L에 대해 OLS로 맞춘 기울기를 구한다.
   - 그 기울기가 3 lifecycle 모두 > 0이고, 중앙 Δ(L = 5,632 − L = 0) > 1 ms이면 그 그룹은 지지다.
   - **8/9 그룹 이상이 지지면 `SUPPORTED`**, 아니면 `NOT_SUPPORTED`. 지지되면 "prefix context 의존 가설을 지지한다"고만 기록한다. attention kernel 귀속까지 입증했다고 쓰지 않는다.
3. decode 통제 대 F1: cell별 상대오차의 중앙값·최대값. mixed 차이에서 decode 몫을 뺀 값은 진단 잔차일 뿐이며, 독립 측정한 prefill 시간이라 부르지 않는다.
4. 탐색 적합(lifecycle 0·1로 적합, lifecycle 2 holdout, 다시 적합하지 않음):
   - M0 `μ_qd`(L 없음)
   - M1 `μ_qd + γ·q·L`(γ 하나)
   - M2 `μ_qd + β_qd·L`(그룹별 기울기)
   - M1d(d마다 γ_d)
   - holdout 잔차의 MAE·최대·상대 최대를 보고한다. holdout을 본 뒤 다시 적합하면 개발로 표시한다.
5. **단일 additive 항 채택 조건(선택 작업 C의 관문)**: 아래를 모두 만족해야 한다.
   - H_L `SUPPORTED`
   - d = 4·7의 모든 cell 도달
   - γ_d의 max/min ≤ 1.5
   - M1 holdout의 d = 4·7 cell 상대 잔차 최대 ≤ 0.10

   하나라도 아니면 단일 항을 강제로 채택하지 않는다. C는 하지 않고, 재사용 FAIL(GTASK25)은 그대로 두고 후속 연구 자료로 끝낸다.

## 5. 일정 규칙

- 실행 순서: `g11/run_d_then_b25.sh`가 D(run_d.sh)를 마친 뒤 B N25 선택 블록(run_b11.sh, 같은 B run dir)을 시작한다. N25 시작 규칙([G11_B_PREREG.md](G11_B_PREREG.md) §3)은 N28 종료 11:52:40 UTC 기준 13:45 UTC 전후 종료 예상으로 충족한다(D 약 30분 포함해도 03:59 UTC 이전).

- D는 B N28 블록 뒤에 한다. 전체 행렬(3 lifecycle, 1개당 약 10–12분 + 재기동)과 선택 B N25가 함께 2026-10-10 03:59 UTC 전에 끝날 때만 시작한다. 결과로 실행 여부를 정하지 않는다.
- 측정 중 script를 고치지 않는다.

## 6. 사전 예측 (기록용)

- H_L: `SUPPORTED`. GTASK25 LONG mixed가 가격보다 31–37 % 비쌌고, decode 몫은 F1과 맞았다.
- q = 128에서는 L 효과가 작다(attention 비용이 q·L에 비례하면 q = 1,024의 1/8). 1 ms 문턱 근처라 그 그룹이 지지에서 빠질 수 있다.
- d에 따라 mode가 다를 수 있다(d = 0 순수 prefill은 eager/NONE, mixed도 NONE). γ_d 비는 1.5 안쪽일 것으로 본다. 확신은 낮다.
- decode 통제는 F1과 ±3 % 안이다.
