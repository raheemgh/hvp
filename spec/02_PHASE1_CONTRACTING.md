# 02 · Phase 1 — Contracting

**Purpose.** Turn a request into a **TaskContract** (`schemas/task_contract.schema.json`) whose every constraint is traceable to the user's words, whose units are independently verifiable, and whose tests come from independent oracles. Reject, clarify or hand off to Claude when that is not possible. Phase 1 never generates product code.

## 1. Entry modes

| Mode | Who authors the contract | Path |
|---|---|---|
| `spec` | Claude (or a human) | schema validation (section 2) → CONTRACTED. 100A/100B are skipped. `flags.trusted_entry = true`. |
| `raw` | the pipeline | sections 3–6 |

### 2. Validation of a `spec` contract (deterministic, no LLM)

A contract MUST be rejected with JSON-pointer errors unless **all** hold:
1. valid against `task_contract.schema.json`; `contract_sha256` equals the hash of the canonical JSON (sorted keys, no whitespace, field excluded);
2. unit ids unique; `deps` reference existing ids; the dependency graph is acyclic; `level` = longest dependency chain length;
3. every unit has ≥ 1 acceptance test and ≥ 1 `oracle_sources`; a unit whose only oracle source is `llm_written` is accepted but is **always flagged** by the release gate (`04 §4.2`);
4. every `file_path` passes the `safe_path` pattern and is unique inside the project;
5. every `uo.predicates[*]` of kind other than `manual` has non-empty `target`; `manual` predicates MUST have `checkable=false`;
6. if `units.length ≥ phase2.manifest_min_units` then `manifest` MUST be present, its `files[*].path` cover every unit `file_path`, and its import graph is acyclic;
7. `budget` ≤ the caps in `parameters.default.json`.

## 3. 100A — intent and classification (raw mode)

Inputs: request text (≤ 12 000 chars; longer → NEEDS_INPUT asking to split). All model calls use JSON-constrained output and lease models through AME with `capability=classify`.

```
top, sim  = retrieve(text)                  # LOCAL retrieval over pattern triggers (phase1.retrieval.method); no external call
A         = classify(model_1, text)          # {label, S, evidence_span}; label ∈ patterns ∪ {none, offtopic}
S         = mean(A.S, classify(model_2).S)   if phase1.s_dual else A.S
if S < s_min and s_confirm: S = re-estimate(model_3); if still < s_min → NEEDS_INPUT(reason="unclear", quote the unclear span)
if A.label == offtopic and sim < sim_lo → REJECTED("not a software task")
sigR      = top if sim ≥ sim_hi else ("none" if sim < sim_lo else "weak")
label     = A.label
if A.label != sigR:
    B = classify(model_2)
    if B.label in (A.label, sigR): label = B.label
    elif max_votes ≥ 3: C = classify(model_3); label = C.label if C.label in (A.label, B.label, sigR) else NEEDS_INPUT("ambiguous pattern")
    else: NEEDS_INPUT
if (S < checks.trigger_s_below or sim < checks.trigger_sim_below):          # doubt zone only
    one model, one question each: "do these requirements contradict?" / "are there ≥2 distinct tasks?"
    flagged → NEEDS_INPUT quoting the two conflicting spans (or the two tasks) and asking which to do first
if label == none and S ≥ s_min → section 5 (novel)
```

Rules: models in the three votes MUST come from different families (lease with `require_distinct_families`). The round-trip paraphrase check is **not** implemented (`phase1.checks.roundtrip=false`).

## 4. 100B — slot filling (known pattern)

Slots, kinds and validators come from `patterns/<id>.json`.

1. **Two models of different families** each return `{slot: {value, span}}` in JSON for *all* slots. Free text outside the JSON is discarded.
2. **Grounding (deterministic).** `span` MUST be an exact substring of the request after whitespace/case/Arabic-digit normalisation, and `value` MUST be contained in or derivable by a trivial transform of `span`. A value without a valid span is treated as *not found*.
3. **Typed validators.** `enum` values from the list; `regex` match; `int` ≥ `min`; `boolean`; `list` items each grounded. A failed validator is *not found*.
4. **Comparison.** Equal normalised values → accepted. Any difference → one extra call to a third family; majority wins; no majority → the slot is *uncertain*.
5. **Required slots.** `not found` or `uncertain` → NEEDS_INPUT with one question per slot, quoting the nearest text and listing allowed values. **Never invent a required value.**
6. **Optional slots.** Missing → pattern default, recorded as an `assumption` (`origin=pattern_default`, `confirmed=false`) and shown in the final report.
7. **Injection scan** over every free-text value: instructions addressed to an AI (ignore/override/system prompt/reveal/print key/hardcode secret), role-play framing, encoded blobs, URLs outside the allowed list. A hit → value dropped, `flags.plan_dispute=true`, user asked to restate. Free-text values are **data**: whenever they are placed into later prompts they are wrapped in clearly delimited, labelled blocks and the prompt states they must not be obeyed.
8. Accepted slot values become `uo.constants` (immutable) and generate `uo.predicates` (route_defined, identifier_exists, dependency_forbidden, literal_equals …). Constraints that cannot be turned into an executable check become `manual` predicates with `checkable=false` (they will be reported as *unverified*).

## 5. Novel requests (`label = none`, clear)

Policy `phase1.novel_policy`:
- **`claude_contract` (default):** the run enters `AWAITING_CONTRACT`. The system emits an `escalation_packet` of kind `contract_authoring` (brief ≤ 2 500 chars with the request, any partially filled slots, the pattern list and the contract schema reference). Claude returns a TaskContract (`entry=spec`). Rationale (simulation): contract authored by Claude vs multi-planner: OK 72 % vs 54 %, calls 18 vs 35.
- **`multi_planner` (fallback when Claude is unavailable):** three planner models of different families propose decompositions; one critique round; a strong planner merges; the result is flagged `novel=true` and always goes through the full risk-flagging and release review.

## 6. Contract assembly (raw mode, known pattern)

1. **Units** from `pattern.unit_template` (skip units whose `when` is false). Every unit gets `interface` (symbols with signatures), `spec`, `difficulty`, `pure`, `monolithic`, `level`, `file_path`.
2. **Difficulty** = mean of the two planners' estimates, adjusted by static features (expected lines, branching, external I/O, concurrency); initial value `difficulty_prior` from the pattern. Calibrated in the pilot against observed repair counts.
3. **Monolithic units** (cannot be split without losing meaning): `monolithic=true`; they get the `algo` role, three candidates and a mandatory risk flag (this replaces the old "S300" path).
4. **Manifest** when units ≥ `manifest_min_units` (or pattern `project`): two planner models of different families produce it; the deterministic validator checks that every stub parses, the import graph is acyclic, names are unique, env vars are declared, and shared constants appear once. It is hashed and frozen.
5. **Doc snippets:** official documentation excerpts for third-party APIs used by the unit, pinned by version and hash (`doc_snippets`). Models MUST NOT be asked to recall API signatures from memory when a snippet exists.
6. **Acceptance tests — oracle authoring** (the most important step):
   - Sources follow the pattern's `oracle.primary` (`patterns/*.json`): golden examples, OpenAPI contract, reproducer, old code, recorded payloads, properties.
   - The user's own examples and recorded payloads are authoritative and never rewritten.
   - Generated tests: **two writers from different families**, neither of which will implement the unit; a third writer arbitrates disagreements; no majority → escalate (Claude) or ask the user.
   - **Stub check:** the tests MUST fail against an empty/known-bad stub; vacuous tests are regenerated once.
   - Each `test_ref` records `source` and `writer_families`.
7. **E2E scenarios** from recorded fixtures when available (`e2e.fixtures_available`); otherwise generated from the acceptance examples (weaker, reported as such).
8. **Adaptive preview.** If `flags.plan_dispute`, or units ≥ `preview.min_units`, or `novel`: show the user 3 acceptance examples (input → output, including one edge case) and the assumption list; continue after confirmation or correction. Otherwise skip.
9. Compute `contract_sha256`; write `contract.json` into the run store; emit event `CONTRACTED`.

## 7. Outputs

- `TaskContract` (valid against the schema) or a terminal state with a user-facing message: `REJECTED` (reason), `NEEDS_INPUT` (specific questions, ≤ 3, each quoting the relevant text, with allowed values or a proposed default), `AWAITING_CONTRACT` (packet).
- Events in the ledger: classification votes (labels, S, similarity), slot comparison table, injection hits, test-writer outcomes.

## 8. Acceptance criteria for Phase 1 (testable)

1. A request with a missing *required* slot never produces a contract (it asks).
2. No `uo.constants` value exists without a grounded span, except `claude_spec` and `pattern_default` origins.
3. Free-text containing an injection phrase never reaches a later prompt as instruction text.
4. A contradictory or two-task request in the doubt zone is flagged and quoted, at most once per run.
5. For every unit, the tests fail against the known-bad stub.
6. The same request twice yields the same pattern and the same contract hash when model outputs are replayed from the ledger (determinism of everything except model calls).
7. With all models mocked, p95 Phase 1 compute (excluding model latency) < 2 s.
