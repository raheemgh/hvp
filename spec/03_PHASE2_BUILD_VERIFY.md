# 03 · Phase 2 — Build and verify

**Purpose.** For each unit of the TaskContract, obtain code that passes deterministic gates and agrees with independent implementations, level by level in dependency order, recording the evidence needed by Phase 3. Phase 2 never edits the contract, the tests or the UO.

## 1. Inputs and outputs

- In: `TaskContract` (frozen), AME leases, worker pool.
- Out: for each unit a verified artifact (content hash) + a unit record of the `EvidenceLedger` (`schemas/evidence_ledger.schema.json`); or a failed unit with the evidence of what failed.

## 2. Role router (the old "200") — deterministic, no LLM

A fixed table maps `role_tag` to an AME capability and a family-diversity requirement:

| role_tag | capability | candidates | notes |
|---|---|---|---|
| api | `codegen_api` | 3 | `require_distinct_families=true` |
| data | `codegen_data` | 3 | |
| glue | `codegen_glue` | 3 | |
| ui | `codegen_ui` | 3 | |
| algo | `codegen_algo` | 3 | also used for monolithic units |

The router issues **one** lease request with `count=3`. Which concrete models satisfy a capability is data in `provider_registry` plus measured pass rates (`ame.ewma_alpha`), not code.

## 3. Manifest-first (units ≥ `manifest_min_units` or pattern `project`)

Before any file is generated, the manifest produced and frozen in Phase 1 is turned into **stubs**: for every file, signatures and docstrings with `raise NotImplementedError`/empty bodies. Deterministic checks MUST pass: all stubs parse, the import graph is acyclic, names do not collide, every env var is declared once, shared constants appear in exactly one module. Each unit is then generated **against the stubs of its dependencies**, never against another unit's generated body. Boilerplate files (`.gitignore`, `.env.example`, `Dockerfile`, lockfile, README skeleton) come from templates in the verified library; models do not write them.

## 4. What a model sees (context discipline)

For one unit: its `spec`, `interface`, the interfaces/stubs of its `deps`, `doc_snippets`, the UO constants relevant to the unit, the acceptance tests *only as examples of expected behaviour when the pattern allows it* (never the hidden regression suite), and the output schema. It does **not** see other candidates' code, the whole project, API keys, or free-text user data except in delimited, labelled blocks. One file per call; files expected to exceed the model's output limit are split into modules in the manifest. Truncated output (unbalanced syntax, missing end marker) is detected by the parse gate and regenerated once.

## 5. Candidates (300 — unit factory)

Three candidates per unit, from **three families** and **three strategies**:

| Strategy | Meaning |
|---|---|
| `from_spec` | implement from the spec and interfaces |
| `tests_first` | model first writes its own extra edge-case tests (kept only as a diagnostic), then implements |
| `template_adapt` | adapt a verified snippet from the library (used when the library has a hit; otherwise falls back to `from_spec` with a different prompt) |

Candidates are generated in parallel. Structured output is required: `{path, code, notes}`.

## 6. Gates (350) — deterministic, in cost order, run on workers

| # | Gate (`gate_name`) | Job kind | Pass criterion |
|---|---|---|---|
| 1 | `parse` | `gate_static` | file parses completely (AST / compiler) |
| 2 | `lint_types` | `gate_static` | linter and type checker report no errors above the configured level; every import resolves against the pinned dependency allowlist |
| 3 | `signature` | `gate_static` | exported symbols and signatures equal the contract interface (AST comparison) |
| 4 | `sast_secrets` | `sast_scan` | no secrets, no forbidden calls (network, subprocess, eval, file access outside the workspace) unless the contract allows them |
| 5 | `acceptance` | `tests` | all acceptance tests pass (junit-style results parsed from the job result) |
| 6 | `property_fuzz` | `fuzz` | for `pure` units, properties/fuzz inputs find no failure |
| 7 | `differential` | `differential` | see section 7 |

A candidate that fails gates 1–6 is *failed* for this round and its failure packet (gate, failing test id, traceback excerpt) is kept for repair. Results are cached by content hash (`cache_key`).

## 7. Selection — differential testing (N-version)

For every unit with ≥ 2 passing candidates:
1. Generate ≥ `differential.min_inputs` inputs (property generators from the unit's type signature + the acceptance inputs + boundary values); run every passing candidate on them in the worker.
2. Group candidates by identical output vectors (exceptions are outputs). "Identical" has ONE definition, used by the acceptance gate, this vote, the test-writer protocol and the pilot scoring (`hvp.core.canon.same_out`): `bool` is not a number (`true` ≠ `1`) and an integral float equals the int (`2.0` = `2`); nothing else is loosened.
3. **One group** → accept the candidate with the best static score (fewest lint warnings, then shortest). Record `agreed=true`.
4. **Several groups, ≥ 3 passing candidates, and one group of ≥ 2** → accept from that majority group. Record `agreed=false`, `diff_dis=true` (raises risk). With exactly 2 passing candidates that differ, no majority exists → treat as rule 5.
5. **All differ** → no acceptance; the unit goes to repair with the diverging inputs as the failure packet.

If only one candidate passes, accept it, record `n_pass=1` (raises risk). If none passes → repair.

## 8. Oracle-suspect rule

If ≥ 2 candidates of **different families** agree with each other on all differential inputs yet fail the **same** acceptance test, mark the test `oracle_suspect`:
1. Do not repair toward the test.
2. Ask the third test writer and compare with the user's examples/fixtures if any.
3. If still unresolved, create an `escalation_packet` of kind `oracle_conflict` (the test, the agreeing behaviour, the spec sentence) and stop work on that unit until answered (`AWAITING_REVIEW`) or the user chooses to proceed with the unit marked `unverified`.

## 9. Repair (400) — surgical and cross-family

Only the failing unit is repaired. The repair packet is minimal: contract spec, interface, the failing test and its output, the traceback excerpt, the last candidate code. Ladder, one attempt per rung, stop at first pass of all gates:

1. `alt_free` — a free model of a **different family** than the author;
2. `strong_free` — the strongest free model available for the capability;
3. `paid_mid` — a paid mid-tier model (optional; skipped if not configured). With `paid_gates` (CR-034) the paid family may also be called at three named gates, each bounded by `paid_max_calls` per unit and reported by name: `danger` (a unit resting on one passing candidate, difficulty >= 0.45, gets an independent second candidate; disagreement escalates), `availability` (fewer than 2 healthy free candidates, or the unit deadline passed) and `repeat` (the same failure twice skips the remaining free rungs);
4. `claude` — via escalation packet (manual) or API, last rung.

Progress monitor: if two consecutive attempts produce the same failing test with an equal traceback signature, the next attempt MUST change model family and add the diverging evidence; no more than the ladder length in total. A repaired unit passes through all gates again, records `repairs[]` in the ledger and becomes a risk contributor.

## 10. Incremental integration (500)

Units are built per dependency level. After each level: the level's verified units are frozen (content hash, immutable), assembled mechanically (no model merges text), the symbol table (AST) is checked for collisions, per-level integration tests run, and the next level starts. Glue code is itself a unit with tests. Later repairs MUST NOT modify frozen units; a needed change creates a new unit version and re-runs dependent units.

Cross-unit checks at this stage: imports resolve to frozen units, function signatures match call sites, route table has no duplicates, env vars used are declared in the manifest.

## 11. Signals recorded for Phase 3 (per unit)

`difficulty`, `n_pass`, `diff_dis` (groups > 1), `repairs[]` (rung, model, outcome), `tests.state` (`trusted` · `single` · `dual_agreed` · `disputed` · `oracle_suspect`), `tests.strength` (line/branch coverage; mutation score when measured), `candidates[*]` (model, family, strategy, gates, defects caught), `plan_dispute` flag from Phase 1.

## 12. Monolithic units (old S300 path)

`monolithic=true` units cannot be split. They use the strongest `algo` models, still produce three candidates, and are always flagged for review in Phase 3 regardless of score.

## 13. Acceptance criteria for Phase 2 (testable)

1. A unit with a syntax error in every candidate never reaches acceptance tests.
2. A candidate importing a package outside the allowlist fails `lint_types`.
3. Two behaviourally different candidates that both pass the acceptance tests are detected by the differential gate when the difference is reachable by the generated inputs.
4. A deliberately wrong test (oracle) triggers `oracle_suspect`, not a code change toward the wrong test.
5. Repairing unit B never changes the hash of frozen unit A.
6. Killing a worker mid-job results in exactly one retry and no duplicate side effects (jobs are idempotent).
7. With mocked models, one 15-unit run completes within the call budget for `project`.

---

## v1.2 amendments (normative; they supersede earlier text where they conflict)

Reference implementation: `src/hvp/phase2/`. Evidence: `reports/FAULT_INJECTION.md` (real code execution, modelled models) and the test-suite.

### A3.1 Flaky tests (CR-007)
A failing case is reproduced `phase2.tests.flaky_reruns` times (default 3), **uncached**. Passes in 0 reruns → real failure. Passes in all reruns → *flaky pass*. Mixed → majority decides, and the case is reported as flaky. Flaky cases never feed `oracle_suspect`, never serve as repair evidence, and always put a note on the unit. *Why:* v1.1 let one environmental glitch condemn a correct candidate or trigger an oracle dispute.

### A3.2 Differential selection (CR-008)
* Tie-break inside the winning group: (lint warnings, measured family rank, index). **Never "shortest code"** (a length bias with no quality meaning). Parameter `phase2.differential.tie_break`.
* Unanimous agreement counts as `agreed` only if the agreeing candidates come from ≥ 2 distinct families (`agreed_requires_distinct_families`); otherwise `same_family_only` is recorded and may flag the unit.

### A3.3 Oracle-suspect, arbiter, quarantine, fallback (CR-011, CR-012) — finding F-2
**Finding F-2.** "≥ 2 families agree with each other while failing the same test" is *also* exactly what a shared (correlated) model mistake looks like, so agreement alone cannot decide *wrong test* vs *wrong code*. v1.2 rules:
1. The user's examples and recorded fixtures are **authoritative and never arbitrated by an LLM** (`golden_authoritative`). A conflict goes to the repair ladder first; only if the ladder is exhausted does the unit escalate, with the note `possible_golden_error`.
2. LLM-written tests that look suspect go to the arbiter (`09`, arbiter role). `KEEP` → the test stands and repair proceeds; `FIX` → the test is replaced; `UNKNOWN` → **quarantine** (`quarantine_unresolved`): the test is dropped, the unit is marked `disputed`, and work continues (v1.1 blocked).
3. **Fallback (`fallback_best_golden`).** If the ladder is exhausted but some candidate passes *every* authoritative test and fails only LLM-written ones, deliver the one with fewest failures, state `unsatisfied`, list `known_failing`, and always flag it. A candidate that fails an authoritative test is never delivered. *Why:* measured false blocks (a correct candidate discarded because of a wrong LLM-written test) were ≈ 10 % of units in v1.1 behaviour.

### A3.4 JavaScript toolchain (CR-009)
Gates for `lang: javascript`: `parse` = `node --check`; `lint_types` = none by default (an offline ESLint MAY be added; absence is recorded, not hidden); `signature` = declared function arity/parameter names; `sast_secrets` = forbidden constructs (`require`, `import`, `process`, `eval`, `Function`, `fetch`, `child_process`, `Math.random`, `Date.now`, `new Date`, …) plus the secret scan; `acceptance` and `differential` run through the **`vm` runner** (`src/hvp/runner/js_runner.js`): the candidate sees no `require`/`process`, string code generation is disabled, each call has its own timeout; outputs are JSON-normalised exactly like Python's. V8 jobs run without `RLIMIT_AS` (V8 reserves address space) but with `--max-old-space-size`. **Scope:** v1 verifies *pure* JavaScript units. A Baileys/Telegram adapter is not a pure unit: keep it thin and put the logic (parsers, reply builders, handlers) in pure functions that take plain objects; a socket-replay harness is a later change request.

### A3.5 Anti-hard-coding gate (CR-014)
After `sast_secrets`, `hardcode` rejects a candidate when, for some test, a *distinctive* input argument (string ≥ 5 chars, container with ≥ 2 elements, |int| ≥ 1000) **and** the matching distinctive expected value both appear as literals in the code. Measured: 0 false positives on all 12 reference solutions and all 172 mutants (164 of them wrong); ≥ 90 % detection on synthetic special-casing. Parameter `phase2.tests.hardcode_gate`. *Why:* repairing against failing tests invites `if x == <input>: return <expected>`.

### A3.6 Truncation (CR-013)
Candidate and repair replies must end with the sentinel (`09` R3). A reply that violates its contract is represented by `TRUNCATED_MARKER`, fails `parse` with `truncated model reply`, and is regenerated once (existing rule).

### A3.7 Pure-unit evaluation protocol
For pure units the worker runs an **`eval` job** (candidate + list of inputs → list of normalised outputs, per-call timeout, network attempts and path violations counted). The admin compares outputs with authoritative expected values and for differential vectors. Both this and junit-style test runs are conformant; `eval` is cheaper, deterministic, and cacheable per (language, code hash, function, input).
