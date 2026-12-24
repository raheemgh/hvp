# 07 · Pilot and calibration

Everything quantitative in this package comes from a simulator with assumed parameters. The pilot exists to replace those assumptions with measurements and to decide, with data, whether the system is worth extending.

## 1. Question the pilot answers

1. On verifiable coding tasks, how do success, silent-failure and false-block rates of HVP compare with (B) one strong model and (C) one free model, using the **same held-out tests**?
2. What does a verified unit cost (calls, tokens, wall time, CPU seconds, Claude tokens)?
3. Do the risk flags actually point at bad units (recall/precision)?
4. Which assumed parameters were wrong, and by how much?

## 2. Task set (golden tasks)

- ≥ 30 tasks to start, target 60; schema `schemas/golden_task.schema.json`.
- Stratified: all 7 patterns; ≥ 20 % adversarial (injection, contradiction, incomplete, multi-intent, off-topic); ≥ 20 % multi-file (≥ 6 files) incl. 3 zip deliveries; ≥ 40 % touching the owner's real domain (WhatsApp/Telegram bots, FastAPI, Supabase) with **real recorded payloads**.
- **Held-out tests:** for every task, ≥ 5 assertions written by the owner or Claude, stored outside the pipeline's reach (`hidden_tests_ref`). The pipeline never sees them; they decide success.
- Expected outcome per task: `proceed`, `clarify` or `reject`.

## 3. Systems compared

| Arm | Description |
|---|---|
| **A** HVP | the full pipeline, config = `parameters.default.json` |
| **B** strong single | one strong model, one prompt with the same request and the same acceptance examples the pipeline receives (no hidden tests), up to the same wall time |
| **C** free single | the best single free model, same conditions as B |

Run each task once per arm (repeat 3× for a subset to measure variance).

## 4. Metrics (definitions are binding)

| Metric | Definition |
|---|---|
| success | outcome as expected **and** all hidden tests pass **and** no UO violation |
| silent failure | verdict `SHIP` without warning (or arm B/C delivery) but hidden tests fail or a UO predicate is violated |
| flagged failure | same failure, but the unit(s) at fault were flagged in `SHIP_WARN`/escalation |
| false block | clarification/rejection/BLOCK when the expected outcome was `proceed` and a correct result was achievable |
| correct block | clarification/rejection exactly when expected |
| flag recall | fraction of failing units that were flagged |
| flag precision | fraction of flagged units that were truly failing |
| warn rate / escalate rate | share of runs with `SHIP_WARN` / with a Claude review |
| cost per verified unit | (free calls, paid $, Claude tokens, CPU-s) per unit that passed hidden tests |
| latency | wall time p50/p95 per task; CPU seconds per task |
| audit gap | disagreement between the pipeline's report and the audit result |

## 5. Audit protocol

- First `pilot.audit_initial_tasks` (100) runs: **every** output audited (hidden tests + Claude review of the artifact).
- Afterwards `pilot.audit_steady_fraction` (20 %) of `SHIP` results sampled, stratified by pattern and risk.
- Sample sizes: **rule of three** — 0 silent failures in n audited `SHIP` runs gives a 95 % upper bound ≈ 3/n (n = 100 → 3 %). To estimate a rate p within ±2 % (95 %): n ≈ 1.96²·p(1−p)/0.02² (p = 3 % → ≈ 280).
- Record each audit as a ledger event so calibration can be recomputed.

## 6. Stages

| Stage | Content | Exit criterion |
|---|---|---|
| S0 dry run | whole pipeline with mocked models/workers; all acceptance criteria of `02`–`04` | all pass |
| S0.5 hardware check | checks B1–B7 in `05 §4.2` on the real laptop | numbers recorded; `workers.concurrency` and limits set |
| S1 smoke | 10 tasks, real models, one pattern at a time | no crashes, ledgers valid, no secret in any artifact/log |
| S2 pilot | 30–60 golden tasks, arms A/B/C | metrics computed; failure analysis written |
| S3 extended | 100–200 runs of A (real usage, audited) | silent-failure bound established; parameters re-fit |
| S4 re-simulate | update the simulator with measured values, rerun ablations | go/no-go on extending patterns |

## 7. Initial go / no-go criteria (themselves assumptions — adjust with evidence)

For tasks covered by a pattern:
- success ≥ 75 %; silent failure ≤ 5 % (95 % upper bound ≤ 8 %); false block ≤ 10 %;
- warn rate ≤ 35 %; escalate rate ≤ 15 %;
- Claude tokens per task ≤ 30 % of arm B's token usage;
- cost per verified unit lower than arm B in free-calls-equivalent, or latency acceptable to the owner.

Decision hints: high silent failure → first inspect oracle independence and E2E coverage (fixtures), then differential inputs, before adding layers; high false blocks → inspect Phase 1 checks, slot validators and defaults; high warn rate → recalibrate `thr_unit`/`topk` using flag precision; high latency → check clean-room caching and worker concurrency; low recall of flags → enable `test_strength` weight if mutation score predicts bugs, else add signals.

## 8. Assumption register

Every row is a simulator assumption or a parameter marked `assumed`. "Measure" says how to replace it. Unless stated, the simulator value is in the second column.

| Quantity | Simulator assumption | Measure by |
|---|---|---|
| Model first-attempt accuracy per capability | skill 0.60–0.985 (task-difficulty adjusted) | per-(model, capability) pass rates from gates and held-out tests |
| Error correlation across models / same family | 0.20 / +0.35 | fraction of units where two models fail the same test in the same way |
| Test-writer oracle error | (1−skill)(0.5+d)·0.5 per writer, 30 % of errors vacuous | compare generated tests to held-out tests; stub-check failures |
| Dual-writer disagreement catch rate | 0.90 | seeded wrong oracles |
| Candidate defects: syntax / API / logic / subtle / secret | (1−s)·{0.10, 0.40, 1.0, 0.5, 0.03}·(0.5+d) | classify every gate failure and every post-gate hidden failure |
| UO violation per unit | (1−s)·0.15 | conformance results vs hidden audit |
| Cross-unit mismatch per unit | (1−s)·0.10·(0.5+d), ×0.3 with manifest | clean-room cross-reference findings, with/without manifest |
| Environment-dependence per run / security finding per unit / packaging defect per project | 3 % / 0.8 % / 3 % | clean-room failures that dev-tree tests missed |
| Gate catch rates: API 0.90, secret 0.98, injected 0.5 | | seeded defects |
| Acceptance-test catch of logic bugs | 0.85 (0.90 with anchored oracles) | mutation testing of accepted units |
| Property/fuzz catch on pure units | 0.40 | seeded logic bugs in pure functions |
| Differential detection when candidates differ | 0.80 (0.85 with ≥ 3) | seeded behavioural differences |
| Per-level integration catch of hidden bugs / cross-unit | 0.45 / 0.50 | integration failures vs later findings |
| Clean-room catch: env 0.95, cross-unit 0.80, security 0.80, injection 0.30, packaging 0.97 | | seeded defects |
| E2E replay catch: real fixtures h 0.50 / oracle 0.60 / plan 0.50; generated 0.20 / 0.20 / 0.15 | | seeded wrong behaviours with and without real payloads |
| Fresh-eyes find 0.35 / 0.25, false alarm 0.06, auto-adjudication 0.60 | | only if enabled |
| Claude review detect 0.70, fix 0.90 | | audits of flagged units |
| Flag recall/precision from the risk score | optimistic (risk tied to difficulty by construction) | flag recall/precision on audited runs; refit weights |
| Difficulty estimates | planner consensus | correlation with repairs and failures |
| Classification noise, S noise, retrieval similarity distributions and thresholds | S noise 0.08 + 0.25·(1−skill); sim_hi 0.70 / sim_lo 0.30 | score distributions on golden tasks; re-pick thresholds for the chosen retrieval method |
| Prompt-injection susceptibility | 0.005–0.20 per model, correlation 0.5 | adversarial tasks |
| Latency: model TTFT/tokens per second, provider queueing | profiles per model | lease reports |
| Sandbox durations: static 2.5 s, tests 4 s, fuzz 8 s, differential 5 s, clean room 45 s (×2 projects), E2E 20 s, stub check 1.5 s, repair re-gate 6 s | | job results on the owner's laptop |
| Calls per run | simple 21, Claude-authored 10, bug fix 16, 8-unit 46, project 82 | ledger usage |
| CPU per run | 190 / 150 / 410 / 720 s | `usage.sandbox_cpu_s` |
| Worker concurrency on 8 GB RAM | 2 (spec default now 1) | hardware check B4: slowdown, peak memory, swap/OOM |
| Laptop slowdown vs the generic machine in the simulator | 1.3–2.0× (estimate) | hardware check B3/B5 |
| Provider capacity (rpm, rpd, resets) | registry placeholders | provider docs + observed 429s |
| Egress latency overhead through the phone proxy; blocks/rate limits on shared proxy exit IPs | not modelled | lease reports per egress profile; compare direct vs proxy per provider |
| Probation thresholds (cap 10 %, 20 successes, canary ≥ 0.80) | assumed | onboarding of the first providers |

## 9. Digital twin

The simulator (kept outside this package until the build phase) is a *digital twin*: after S3, replace its parameters with the measured values above, rerun the ablations (dual writers, third candidate, manifest-first, risk flags, fresh eyes, clean room, E2E) and update `parameters.default.json` and `parameters.status.json` (`assumed` → `measured`). Any decision in the log (`01 §8`) whose evidence changes MUST be revisited through a Change Request.

## 10. What the owner provides

1. `provider_registry.json` (≥ 10 endpoints, real limits, data policies, terms notes).
2. Recorded real payloads from the running bots (Baileys messages, Telegram updates, Supabase responses) with approved expected replies.
3. 30–60 golden tasks with hidden tests (Claude can help write the tests).
4. The laptop prepared as a worker (`05 §3.3`) and the hardware-check numbers B1–B7 (`05 §4.2`).
5. The phone egress proxy working (or the decision to use split-tunnel proxy or direct routes per provider, `05 §1.1`).

---

## v1.2 amendments (normative)

### A7.1 The comparison ladder replaces the two-arm comparison (CR-010)
The v1.1 comparison used one strong model with a single prompt as the baseline. That baseline is weak (no test-and-repair loop) and would flatter the pipeline. The pilot MUST run this ladder on the **same tasks, hidden tests and call budgets**:

| Arm | System |
|---|---|
| C0 | best free model, first output that parses |
| C1 | C0 + gates (user examples) + repair loop (same model) |
| C2 | C1 with 3 candidates from 3 families (first that passes) |
| C3 | C2 + differential selection |
| H | full pipeline (dual-writer tests, oracle-suspect, ladder, flags) |
| S0 / S1 | strong model one-shot / strong model + the same loop as C1 |

Decision rule: a layer is kept only if it improves *silent failure* or *success* over the previous arm by more than its paired-comparison noise (use McNemar-style paired counts — arms share tasks), at an acceptable warning and call cost. If H does not beat C3 on silent failure by a margin the owner accepts, the pilot recommends simplifying to C3.

### A7.2 Metrics added
`success` (correct delivery, flagged or not), `silent failure` (wrong and unflagged), `caught by flag`, `warn rate`, `blocked`, **`false block`** (blocked although some generated candidate was correct), `flag recall/precision`, `LLM calls per task`, and `Claude touches per task` (the manual rung is a cost).

### A7.3 Digital twin
The v1.1 simulator was not part of the package. v1.2 ships `src/hvp/sim/` (fault-injection with real execution + analysis). It does **not** replace the pilot: it models the models.
### A7.4 The pilot runner (real providers) — `src/hvp/pilot.py`, pack in `pilot/`
`hvp pilot run` executes the A7.1 ladder on real providers: arms are `single` (one model, first reply that parses) or `hvp` with profile `full` | `vote` | `loop` and tiers `workers` / `thinker`. Every delivered file is scored against **hidden suites the pipeline never sees**; tokens come from the provider's `usage` (estimated and flagged when absent); cost comes from a prices file (unpriced calls are reported, never hidden). The report gives success, silent failure, flagged-wrong, undelivered, tool errors (quota/network, *not* model errors), calls, tokens, cost per run and **per correct run**, a per-task matrix and paired comparisons. The shipped pack has 12 tasks whose specifications were validated by independent implementations written from the text alone (`tests/test_pilot_pack.py`). `hvp pilot arms` derives configuration A (single / loop / vote / full) from a probed registry (families ranked by canary pass rate: workers = top three, thinker = best). The three planned configurations are three arms that differ only in registry and tiers (A all free · B cheap-paid thinker · C top-tier thinker with cheap-paid workers).
