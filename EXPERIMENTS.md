# Experiment log

Every number here was measured. Where models were **simulated**, it says so. Small samples are marked as such.

## Summary

| # | Stage | Question | Outcome |
|---|---|---|---|
| 1 | Simulation with fault injection | Which layers should matter? | Loop and voting help; more candidates alone do not |
| 2 | Verification of the verifier | Can the tooling be trusted? | Ten design and code defects found and fixed |
| 3 | Phase 1: free models | Does it work with real models? | Correct deliveries, poor completion, no gain over a loop |
| 4 | Paid-call safety | Can spending run away? | Four fail-open paths found and closed |
| 5 | Benchmark packs | Where do single models fail? | Strong cheap models saturated pack after pack |
| 6 | Long specifications | Why did composite tasks fail? | The pipeline was truncating the specification |
| 7 | Probes for blind spots | Position effects? Biased references? | Neither found; one real specification gap |
| 8 | Ambiguity calibration | Would the pyramid flag what one model misses? | One model missed nothing |
| 9 | Final stress test | Pyramid against its best member | Equal result, about 2.4× the cost |

## 1. Simulation with fault injection (models simulated, execution real)

12 pure-function tasks, 164 behaviourally distinct faulty implementations produced by mutation, each executed in the sandbox. Each arm ran 3,600 times with paired randomness. Model error rates and correlation were declared assumptions.

| Arm | What it is | Success | Silent failure | Calls per unit |
|---|---|---|---|---|
| C0 | one free model, one try | 80.7% | 19.3% | 2.0 |
| C1 | C0 + gates + test-and-repair | 88.8% | 10.8% | 1.2 |
| C2 | three models, no vote | 88.1% | 11.8% | 3.1 |
| C3 | C2 + differential vote | 92.9% | 7.0% | 3.1 |
| H | full pipeline | 95.8% | 2.1% | 8.6 |
| S0 | strong model, one try | 94.6% | 5.4% | 2.0 |
| S1 | strong model + same loop | 96.7% | 3.3% | 1.0 |

What it already warned about:

- Several candidates **without** voting add nothing.
- The full pipeline with free models did **not** beat a strong model with the same loop (lower silent failure, lower success).
- It would win only if the strong model's base error is high or cheap models' errors are nearly independent. The real experiments later tested exactly this.

Details: [`docs/SIMULATION_REPORT_AR.md`](docs/SIMULATION_REPORT_AR.md), [`reports/`](reports/).

## 2. Testing the tester: defects found before trusting any number

| Defect | Fix | Measured effect |
|---|---|---|
| Risk score did not flag gaps in evidence | independent flag rules, then calibration | behaviour documented |
| Suspect-test rule misfired when two models shared a mistake | arbiter decides; golden examples never arbitrated | wrong blocking 10.0% → 0.0% |
| One flaky test condemned correct code | rerun three times and quarantine | success 78.0% → 96.1% at 5% noise |
| Flagging any flakiness flooded warnings | minimum flaky fraction | flag rate made usable |
| A truncated reply passed as valid syntax | mandatory end marker | every cut point detected |
| Experiments not reproducible (`hash()`) | stable hashing + determinism test | identical across processes |
| “Shortest wins” looked best only because mutants are longer | removed, with a control arm | the gain was illusory |
| Hypothesis “model-written tests only for hard units” | tested and **rejected** | 94.9% against 95.8% |
| Client did not switch providers on failure | exclude failing endpoints within a call | runs survive 429 and 500 |
| A parameter in the spec was missing from the schema | added and validated | — |

## 3. Phase 1: free models (12 tasks, hidden tests)

| Run | Result |
|---|---|
| Smoke (12 runs) | 100%, no run errors |
| Full (144 runs) | one try 94.4% · loop 100% · vote 100% · full pyramid 61.1% (all losses were run errors) |
| Harder subset | vote 36/36 · pyramid 21 correct, 8 run errors (stopped early at 29 of 36) |

- Every delivered solution (about 200) passed its hidden tests.
- The loop matched the pyramid's correctness; the pyramid averaged 7.2 calls per unit.
- Completion of 50–72% came from the network and rate limits, not from reasoning.
- Six defects fixed, including an undefined network profile that silently bypassed the proxy, and a circuit breaker that could never open.

A later free-model pilot on harder tasks lost most pyramid runs to infrastructure errors and exposed a defect in **our own grader**: hidden cases demanded behaviour the specification never stated. It was fixed and the delivered code rescored.

## 4. Paid-call safety

Before spending real money, reviews found ways the guard could fail open:

- ceilings set to `0`, `0,8` or `abc` silently meant **no ceiling**;
- a truncated ledger read as $0 and reset the total;
- a provider could bill above the price the local ceiling assumed;
- a paid model family could be answered silently by a free one.

All now fail closed. Later paid runs exposed timeouts, retries that could double-bill, and reasoning that consumed the whole token budget; each is logged in the change log.

## 5. Benchmark packs: searching for a gap

A pyramid can only help where its members fail. I built increasingly hard packs, each with hidden tests and reference implementations.

| Pack | Result |
|---|---|
| Hard | two cheap paid models solved 18/18 |
| Hard, second version | six models reached 100% after a defect in our checker was fixed |
| Long (20 functions in **one** reply) | four models scored 18, 17, 15 and 14 of 20 |
| Long, one function per call | two cheap models 20/20, a third 18/20 |

A single long reply loses units that the same models solve piece by piece. **In these runs, decomposition mattered more than model count.**

A small vote trial (4 units): a correct candidate existed in 4 of 4, the vote delivered a correct one in 3 of 4.

## 6. Composite tasks and silent truncation

Cheap models seemed to fail on composite tasks. The cause was ours: the prompt builder cut long specifications.

| Task | Model A | Model B | Model C |
|---|---|---|---|
| quote | 22.3% → 100% | 80.0% → 100% | 66.9% → 100% |
| intake batch | 67.7% → 100% | 69.5% → 100% | 69.5% → 100% |

Models A, B, C are GPT-6 Luna, Claude Haiku 5.5 and Muse Ember. A third composite with an intact specification gave 95.8%, 60.8% and 100% (one run each).

**Lesson:** check that the input arrives whole before blaming the model.

## 7. Probes for blind spots

- **24 independent rules in about 9,000 characters**, two orders: every model followed 24 of 24. No “lost in the middle” effect for clear rules.
- **Reference bias:** outside models agreed with the hidden references on 1,002 of 1,002 cases.
- **Directed search for separating inputs:** one real gap in a specification, none in 15 other units.

## 8. Ambiguity calibration

Idea: the pyramid's special value might be flagging ambiguity instead of guessing silently. Five specifications each carried one planted ambiguity with two or three readings, scored by executing reference implementations, not by judgement.

- Each of three models, asked to list ambiguities, flagged **5 of 5**.
- Their code chose different readings on only **1 of 5**, so a vote would rarely notice.

Asking one model was enough. Limits: five items, one call each, false alarms on clear specifications not measured.

## 9. Final stress test

A certified SMT solver (mixed integer and real arithmetic with uninterpreted functions) in TypeScript, zero dependencies, authored with Gemini together with a 100-point grader. Rules fixed in advance: repairs see only compiler errors and 8 visible checks; the 100-point grader stays hidden; each side gets at most 5 calls; the pyramid wins only with a lead of 20 points or more.

| Attempt | Hidden score | Cost |
|---|---|---|
| Model C, first try | 88 | $0.030 |
| Model A, first try | 44 | $0.009 |
| Model B, first try | 0 (paid, empty reply) | $0.032 |
| Pyramid: best first try + one repair by Model B | **100** | **$0.104 total** |
| Model C alone + one repair of its own | **100** | **$0.043 total** |

**What the pyramid did do:** without knowing in advance which model would be good, selection picked the 88 and avoided the 44 and the 0. That is real insurance against choosing the wrong model. It does not exceed the best member, and here that member was also the best or tied in the other recent measurements.

One task, one run: a signal, not a proof. The pre-set condition was not met, so the project was closed.

To rerun: see [`experiments/uflira/`](experiments/uflira/) (the script expects this project's client and spend guard).

## What I take away

1. A test-and-repair loop with good visible checks did the work credited to “more models”.
2. Models from different vendors often share the same reading of a specification; voting cannot catch a shared mistake.
3. Verify the input, the grader and the spend guard before reading any score.
4. Fix success criteria before the run, and stop when they are not met.

## Not measured

- False-alarm rate on unambiguous specifications.
- Tasks where every single model still fails after repair.
- The isolated effect of each layer with real models (no ablation).
- The pipeline on large multi-file or stateful software.
