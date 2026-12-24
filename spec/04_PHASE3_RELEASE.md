# 04 · Phase 3 — Release

**Purpose.** Decide whether and how to hand the result to the user, using evidence that is as independent as possible from the generators. Phase 3 converts remaining uncertainty into *visible* statements: verified / assumed / unverified, plus a short list of files to check.

## 1. Inputs and outputs

- In: frozen units, `EvidenceLedger`, `TaskContract` (with UO predicates, fixtures, packaging).
- Out: `ReleaseDecision` (`schemas/release_decision.schema.json`), the artifact(s) with hashes, a human-readable report, feedback hooks.

## 2. 600 — Conformance (requirements → executable checks)

Each `uo.predicates[*]` is compiled to a deterministic check:

| kind | check |
|---|---|
| `identifier_exists` / `identifier_forbidden` | AST symbol table |
| `literal_equals` / `numeric_constant` | AST constant lookup |
| `route_defined` | route table extraction from the framework adapter |
| `dependency_allowed` / `dependency_forbidden` | import graph + lockfile |
| `file_exists` | archive listing |
| `regex_present` / `regex_absent` | text search with explicit scope |
| `manual` | not executable → reported under **unverified**, never assumed satisfied |

Output: a **traceability matrix** `requirement → check → result → evidence`. A failed checkable predicate is a *hard* failure: repair the implicated unit (budget `phase3.repair_budget`); unresolved → `BLOCK`.

## 3. 650 — Clean room (verification of the packaged artifact)

The clean room verifies **what the user will receive**, not the development tree.

1. Build the artifact (section 7 for archives) and compute its hash.
2. Extract it into a fresh directory inside a fresh worker environment (no caches from earlier jobs except the offline dependency store).
3. Install from the lockfile **offline**; any need for network fails the job.
4. Run: full test suites (unit, integration, acceptance), parse/lint/types for the whole project, whole-repository SAST and secret scan, dependency audit against an offline advisory database, and the **cross-unit consistency** check (symbols, routes, env vars, DB columns/tables, message formats used in more than one unit).
5. **E2E replay** of recorded fixtures against the running app (`e2e.scenarios`): HTTP requests, bot message payloads, CLI golden files, or old-vs-new characterization runs, depending on the pattern. Fixture-based replay is the strongest independent evidence in the system; if no fixtures exist, replays are generated from the acceptance examples and the report says so.
6. **Smoke start** for apps: start, health check, shut down cleanly within `phase3.clean_room_timeout_s`.

Failures are localized to units (test → unit mapping, bisect over integration order if needed) and routed to repair (Phase 2 ladder from `strong_free`), within the Phase 3 repair budget. Environment-dependence failures (works only in the dev tree) and packaging failures are fixed deterministically where possible (rebuild).

## 4. 700 — Release gate

### 4.1 Unit risk score

```
risk(u) = w.difficulty * u.difficulty
        + w.single_candidate_passed   * [u.n_pass <= 1]
        + w.differential_disagreement * [u.diff_dis]
        + w.per_repair * min(3, len(u.repairs))
        + w.tests_disputed * [u.tests.state in {disputed, oracle_suspect}]
        + w.plan_dispute   * [contract.flags.plan_dispute]
        + w.novel          * [contract.flags.novel]
        - w.trusted_discount * [contract.flags.trusted_entry]      # default 0 (no discount)
        + w.test_strength  * (1 - strength(u))                      # default 0 until the pilot validates it
```
Weights: `config/parameters.default.json › phase3.risk_weights`. `strength(u)` = mutation score if measured, else mean of line/branch coverage, else omitted.

### 4.2 Flagging

`flagged(u)` if **any**: `risk(u) ≥ thr_unit`; or the run has ≥ `topk.min_units` units and `u` is among the top `ceil(topk.frac × units)` by risk; or `u.monolithic`; or the unit's only oracle source is `llm_written`; or a fresh-eyes finding is unresolved (`review`). `run_risk = max risk(u)`.

### 4.3 Verdict

```
if any hard failure unresolved                       → BLOCK   (partial delivery, section 6)
elif run_risk ≥ thr_run  or  unresolved review
     or (units ≥ topk.min_units and topk.escalate and flagged ≠ ∅)
                                                     → ESCALATE: build escalation_packet(kind=release_review) with ONLY the flagged units
                                                       then, after the review response is applied → SHIP_WARN
elif flagged ≠ ∅                                     → SHIP_WARN (list the flagged files + 1–2 concrete manual checks each)
else                                                 → SHIP
```
Hard failures: failing checkable UO predicate, clean-room build/test failure, security finding, E2E failure, package integrity failure — each after the repair budget.

### 4.4 Escalation packet (Claude outside the loop)

`escalation_packet.schema.json`: brief ≤ 2 500 chars; UO summary; for each flagged unit the code excerpt and a ≤ 800-char evidence line; ≤ 8 specific questions (yes/no, choice, or short text). Never the whole project. Mode `phase3.escalation.mode`: `manual_packet` (default: the packet is written to `runs/<id>/escalation/` and shown to the user; run state `AWAITING_REVIEW`; the user pastes the strict-JSON `review_response` back) or `api` (a configured strong model answers). A review response may contain unified diffs; the orchestrator applies them to the unit, re-runs the unit's gates and the clean room, and never trusts the diff blindly.

### 4.5 Manual checks

For every flagged unit generate ≤ 2 concrete checks a human can do in minutes (inputs to try, expected outcome), derived from the unit's weakest evidence (e.g. "only one acceptance example for the error path"). Total ≤ 6 per run.

## 5. 725 — Fresh eyes (optional, off by default)

For novel or large runs: for flagged units, a model from a family not used in that run writes adversarial tests *after seeing the code*. Findings are adjudicated against the contract/examples; unresolved findings set `review`. Simulation: no reduction of silent failures, small OK gains for +18–40 s — enable only if the pilot shows value (`phase3.fresh_eyes.enabled`).

## 6. Partial delivery on BLOCK

Deliver verified units that pass their own gates and the clean room *as a subset*, plus stubs with failing tests for the rest, clearly labelled `partial=true`, `failed_units=[...]`, and the shortest description of why. A partial result is never packaged as if complete.

## 7. Archive (zip) specification

The archive is produced by a **deterministic script**, never by a model:
1. entries sorted by path; fixed timestamp (`SOURCE_DATE_EPOCH` or constant); fixed permissions (files 0644, scripts 0755 only if declared); no symlinks; UTF-8 names; LF line endings unless the contract says otherwise;
2. every path must pass the `safe_path` rules (relative, no `..`, no absolute paths, no drive letters, no NUL, no case-colliding names);
3. size limits: total uncompressed ≤ `limits` (default 50 MB), file count ≤ 2 000, compression ratio ≤ 100:1 (zip-bomb guard);
4. contents: source, lockfile, `.env.example` (no real values), `README.md` generated from the contract, `MANIFEST.sha256`, `REPORT.md` (verified / assumed / unverified);
5. verification: `zip_verify` job extracts the archive in the clean room (integrity test, path-traversal check, secrets scan, manifest hashes), then the run proceeds as in section 3;
6. the SHA-256 of the archive is stored in the `ReleaseDecision.artifacts` and shown to the user.

## 8. 750 — Delivery and learning

**Report** (always, in the user's language): verdict; what was verified (traceability matrix summary, tests, replays); what was assumed (assumption list with the pattern defaults); what is unverified (manual predicates, non-testable qualities); flagged files and manual checks; artifact paths and hashes; cost summary (calls, tokens, Claude calls, wall time).

**Delivery channels:** CLI, local web UI. Optional adapters (off by default, need extra outbound internet): Telegram.

**Feedback capture:** user accepts / rejects / edits; runtime errors reported back (log lines tagged with `run_id`); each becomes a ledger event. Feedback calibrates: per-(model,capability) pass rates (AME), risk weights and thresholds, pattern slots and defaults.

**Verified library promotion.** A unit enters the verified library only if: all gates and the clean room passed, risk below `thr_unit`, no repairs beyond one, and either the user accepted it or it has run N days without a reported fault. Demotion: any later fault attributed to the unit. Library entries are keyed by `contract` hash of the unit and carry provenance.

**Audit sampling.** During the pilot every output is reviewed; afterwards a fraction `pilot.audit_steady_fraction` of `SHIP` results is reviewed to estimate the true silent-failure rate. Results are stored as ledger events.

## 9. Acceptance criteria for Phase 3 (testable)

1. A planted failing UO predicate (e.g. forbidden dependency present) always yields repair or `BLOCK`, never `SHIP`.
2. A package that works only in the development tree fails the clean room.
3. A planted wrong behaviour covered by a recorded fixture is caught by E2E replay.
4. The archive builder produces byte-identical output twice from the same inputs.
5. An archive containing `../x`, an absolute path, a symlink or a zip bomb is rejected.
6. `SHIP_WARN` always lists the flagged files; `SHIP` never has a flagged unit.
7. An escalation packet never contains more than 12 items or > 6 000 chars per excerpt, and validates against its schema.
8. Partial delivery never presents failing units as complete.

---

## v1.2 amendments (normative)

Reference implementation: `src/hvp/phase3/risk.py`. Evidence: `reports/FAULT_INJECTION.md` (calibration).

### A4.1 The v1.1 defect (CR-006)
With the default weights a *clean hard* unit (difficulty 0.8) scores 0.36, a unit that only one candidate passed scores 0.425 and a differential disagreement alone scores 0.425 — all below `thr_unit = 0.5`; top-k never applies to runs of fewer than `topk.min_units`. Evidence gaps therefore shipped unflagged.

### A4.2 Flagging rules (replace the v1.1 list)
A unit is flagged if **any** of: `risk ≥ thr_unit`; top-k rule (runs ≥ `topk.min_units`); `monolithic`; LLM-written-only oracle; and, per `phase3.flagging` (each switch is a parameter): `diff_disagreement`, `same_family_agreement`, `flaky`, `known_failing`, `repaired_min` (0 = off), `single_pass`, `tests_disputed`, `hard_difficulty` (null = off).

### A4.3 Calibrated defaults (CR-006 revised by measurement)
The first proposal switched every evidence gap on. The calibration (fault injection, 3 600 unit runs) showed that `single_pass`, `hard_difficulty` and `tests_disputed` add large warning load for almost no extra recall (`tests_disputed` has lift ≈ 1×: it says nothing about the code). Shipped defaults: `diff_disagreement`, `same_family_agreement`, `flaky`, `known_failing` **on**; `single_pass`, `repaired_min`, `tests_disputed`, `hard_difficulty` **off**; `thr_unit = 0.65`. A high-stakes profile MAY switch `single_pass` and `repaired_min = 1` on. These are `assumed` values: re-calibrate in the pilot (`07`).

### A4.4 Honest expectation
Warnings are weak evidence: even the best rule has a few-times lift over the base wrong-delivery rate, so most warnings are false alarms. Their purpose is to *prioritise review*, not to certify.

### A4.5 Top-k and review load
`topk` always flags `ceil(frac × units)` units in runs of ≥ `min_units` and, with `escalate = true`, escalates whenever anything is flagged — in practice almost every run of ≥ 6 units needs a Claude review. For a zero-budget owner set `topk.escalate = false` (flagged units are then shipped with warnings) unless the run is high-stakes.
