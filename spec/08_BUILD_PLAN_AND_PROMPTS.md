# 08 · Build plan and builder prompts

## 1. Where to build — decision

**Build in separate, short conversations, one per module, driven by the prompts below.** Reasons: (a) the design conversation is very long and a long context degrades code quality and recall of details; (b) each module gets the spec files it needs and nothing else; (c) tests are written first from the spec's acceptance criteria, so the *spec* — not the builder's memory — is the oracle (the same principle the system uses); (d) a fresh reviewer can inspect each module with a clean head.

Split by where the code can be verified:
- **Logic modules (M0, M3, M4, M5, M6, M7)** can be built and tested with mocked models/workers anywhere that runs Python, including a chat environment with code execution. Always ask the builder to run the tests and paste the output.
- **Infrastructure modules (M1 gateway against real upstream, M2 sandbox)** MUST be tested on the laptop with the real runtime (Podman/Docker/VM). A chat sandbox cannot validate them.
- An agentic coding tool running in a terminal on the laptop (for example Claude Code, if it fits your plan — check current availability and limits) is a good fit for M1/M2 because it can run the containers. Same prompts, same rules.

Spec changes never happen inside a builder conversation. A builder that disagrees with the spec lists it under "Spec questions"; changes are decided in the design conversation as Change Requests.

## 2. Recommended stack (flexible, minimal dependencies)

Python ≥ 3.11 · `asyncio` · `httpx` · SQLite (WAL) · `jsonschema` (or `pydantic` v2 generated from the schemas) · FastAPI + uvicorn (gateway, local UI) · `pytest`, `hypothesis` · `ruff`, `mypy` · scikit-learn TF-IDF or `rank-bm25` for retrieval · inside workers: pytest, ruff/mypy (+ eslint/tsc if JS), semgrep or bandit, gitleaks (offline rules), pip-audit/npm-audit with an offline advisory DB · Podman or Docker (or bubblewrap/nsjail) for sandboxes.

Repository layout:

```
hvp/
  spec/                 # this package, read-only
  src/hvp/{core,ame,worker,phase1,phase2,phase3,orchestrator,ui,pilot}/
  tests/{unit,integration,security,e2e_mock}/
  images/               # sandbox image recipes (pinned digests recorded)
  tools/                # one-off scripts
  pyproject.toml  Makefile  README.md
```

## 3. Module order and attachments

| Module | Depends on | Attach these spec files |
|---|---|---|
| M0 Foundation | — | `00`, `01 §4–6`, `06`, all `schemas/`, `config/`, `examples/` |
| M1 AME gateway | M0 | `05`, `06`, `schemas/{common,lease_request,lease,lease_report,provider_registry,deployment}`, `config/`, matching examples |
| M2 Worker + sandbox | M0 | `05`, `06`, `schemas/{common,job_spec,job_result,deployment}`, `config/`, examples |
| M3 Phase 1 | M0, mock M1 | `02`, `patterns/`, `schemas/{common,task_contract,pattern}`, `config/`, examples |
| M4 Phase 2 | M0, M2 interface | `03`, `schemas/{common,task_contract,evidence_ledger,job_spec,job_result}`, `config/` |
| M5 Phase 3 | M0, M2, M4 | `04`, `schemas/{common,release_decision,escalation_packet,review_response,evidence_ledger,task_contract}`, `config/` |
| M6 Orchestrator + UI | M0–M5 | `01`, `00`, `05 §1.2`, all schemas |
| M7 Pilot harness | M0–M6 | `07`, `schemas/{golden_task,evidence_ledger,release_decision}`, `config/` |
| M8 Hardening | all | `06`, `07 §6–7` |

Order: M0 → (M1 ∥ M2) → M3 → M4 → M5 → M6 → M7 → M8. Review gates: after M0, after M1+M2 (security review), after M5, before the pilot.

## 4. Rules that apply to every builder conversation

Paste this block at the top of every prompt (it is repeated in each prompt below as `[COMMON]`).

```
[COMMON]
You are implementing ONE module of HVP exactly as specified in the attached spec files, which are the single source of truth.
1. Do not change schemas, thresholds, loop budgets or security rules. If something is ambiguous or seems wrong, do NOT guess: list it under "Spec questions" at the end.
2. Tests first. Turn the acceptance criteria listed below into pytest tests, show them, then implement until they pass. Run the tests and paste the full output. No claim of success without pasted output.
3. No network in tests. Mock providers, workers and clocks. Use dependency injection for model clients, workers, time and randomness so everything is deterministic.
4. Read every tunable value from config/parameters.default.json (or an override file); never hard-code a number that appears there.
5. Validate every JSON object crossing the module boundary against its schema, on input and output.
6. 06_SECURITY.md is binding. Add security tests for every rule that touches this module.
7. Minimal dependencies; justify each new one in one line.
8. Deliver complete files (not fragments), typed (mypy-clean), linted (ruff-clean), with docstrings stating the spec section implemented.
9. Finish with: file list, how to run tests, what is NOT implemented, assumptions, and "Spec questions".
```

**Definition of done (every module):** tests pass and are pasted; mypy/ruff clean; ≥ 85 % line coverage of core logic; all boundary objects schema-validated; module README; no TODO/FIXME; security tests included; "Spec questions" answered or logged.

## 5. Prompts

### M0 — Foundation
```
[COMMON]
MODULE M0 Foundation (spec: 00, 01 §4–6, 06). Implement package hvp.core:
- config loader/validator (parameters.default.json + optional override; reject unknown keys; check cross-field rules: thr_unit <= thr_run, sim_lo < sim_hi, budgets monotonic);
- schema registry + validate(obj, schema_name) with clear JSON-pointer errors; canonical JSON + sha256 helper (sorted keys, no whitespace, a field excluded when hashing itself);
- safe_path validator (identical semantics to common.schema.json safe_path) plus path joiner that refuses escape;
- append-only event ledger (JSONL) with hash chaining and verify() that detects tampering/truncation/reordering;
- content-addressed store; run store layout runs/<run_id>/...; clock and id generators (injectable);
- logging with redaction of keys/tokens/Authorization.
Acceptance tests: canonical hash is stable across key order and platforms; every schema example in spec/examples validates and each of 10 mutated examples fails; safe_path rejects ../x, /abs, C:\x, NUL, leading dot-dot after normalisation, case-colliding names; ledger verify() fails after editing/deleting/reordering any line; redaction removes sk-/Bearer/api-key patterns in nested log fields; config loader rejects thr_unit > thr_run; CAS round-trip and corruption detection.
```

### M1 — AME gateway
```
[COMMON]
MODULE M1 AME gateway (spec: 05 §2, 06). Implement hvp.ame: provider registry loader (schema-validated), vault abstraction (backends: OS keyring, encrypted file, env-for-tests), lease issuance (lease_request -> lease objects), selection policy exactly as 05 §2.2, quotas (rpm/rpd/tpm/tpd with reset policies), circuit breakers, priority reservation, EWMA statistics fed by lease_report, canary scheduler interface, sensitivity enforcement, an OpenAI-compatible local proxy (POST /v1/chat/completions, loopback only) that maps lease_token -> endpoint and injects the real key, per-provider egress routing from deployment.egress (direct, HTTP CONNECT proxy, SOCKS5; fail_closed; health probes), and the provider onboarding workflow of 05 §2.7 (add at runtime without restart: probe -> canary -> probation -> promotion; works with 1 or 50 providers). Provide a fake upstream server and a fake CONNECT proxy for tests.
Acceptance tests: distinct families honoured or fewer leases returned with a reason; P0 capacity reserved under load; 429 with Retry-After pauses only that endpoint; breaker opens after N failures and half-opens with one probe; lease token rejected when expired, for another run, or for another endpoint; the real key never appears in any lease, log line, error message or response (grep test over all outputs); restricted requests are refused when only unknown/training providers exist; daily quota resets by policy; selection prefers higher measured pass rate once enough samples exist; gateway refuses non-loopback binding unless explicitly configured; with the proxy down a fail_closed provider is marked unavailable and traffic never goes direct; a non-fail_closed provider may fall back to direct; probation providers never exceed the traffic cap and never receive P0/P1 or restricted traffic; a provider added while running becomes selectable only after canary + probation rules; proxy URL that is not loopback/private is rejected.
```

### M2 — Worker and sandbox runner
```
[COMMON]
MODULE M2 Worker + sandbox (spec: 05 §3, 05 §4, 06). Decision D1 is resolved: admin on the Windows 11 Home host; worker in a dedicated WSL2 distro with rootless Podman (or Docker Engine); transport stdio_pipe via wsl.exe; VirtualBox as fallback backend; .wslconfig/wsl.conf exactly as in 05 §3.3. Implement hvp.worker: SQLite job queue with visibility timeout and idempotency (cache_key), worker agent pull loop (long-poll to the admin over the private link), sandbox runner abstraction with at least one real backend for the chosen OS (rootless Podman/Docker, or bubblewrap) and a fake backend for tests, job execution (fetch content-addressed bundle, verify sha256, run commands, enforce limits, collect junit/coverage artifacts), result production per job_result schema, offline dependency store handling, policy-violation detection.
Acceptance tests (security suite, all MUST be contained and reported): fork bomb, memory bomb, disk fill, infinite loop, huge stdout, network attempt (must fail the job even if tests pass), reading host paths, symlink escape from the workspace, /proc and environment probing (no secrets present), writing outside the workspace, attempting to install a non-allowlisted package. Functional: job retried exactly once after worker kill; identical cache_key returns cached result without re-running; bundle with wrong hash rejected; results validate against job_result schema; workspace destroyed after each job; two concurrent jobs do not see each other's files.
Also implement (a) a preflight checker that refuses to start unless automount, interop and appendWindowsPath are disabled, /mnt/c is inaccessible, cmd.exe cannot be run and the job container has no network, recording the WSL networking result; (b) `hvp bench`, which runs the measurable parts of hardware checks B3-B5 of 05 §4.2 (test-suite timing, two parallel jobs slowdown, peak memory, 10-minute throttling drift) and writes bench_report.json.
Note: real-backend tests MUST be runnable on the laptop via `make test-sandbox`; the fake backend runs everywhere.
```

### M3 — Phase 1
```
[COMMON]
MODULE M3 Phase 1 (spec: 02, patterns/*.json). Implement hvp.phase1 with a ModelClient interface (mockable): local retrieval (TF-IDF or BM25 over pattern triggers), 100A classification with voting and dual S, doubt-zone checks, slot filling with spans, deterministic grounding, typed validators, injection scan, optional-slot defaults recorded as assumptions, novel policy handling, contract assembly from the pattern unit_template (when-expressions), difficulty estimation hooks, manifest validator (stubs parse, acyclic imports, unique names, env vars), oracle authoring flow (dual writers via ModelClient, stub-check via a SandboxClient interface), spec-mode contract validation, NEEDS_INPUT message builder.
Acceptance tests: all 8 criteria in 02 §8; table-driven scenarios with scripted mock models: clear request, missing required slot, vague, contradictory (doubt zone), off-topic, two intents, injection inside a free-text slot, novel (both policies), spec-mode valid/invalid (cycle, bad path, missing tests, wrong hash); grounding rejects a value whose span is not a substring; Arabic digits and whitespace normalisation; same inputs + replayed model outputs give identical contract hash.
```

### M4 — Phase 2
```
[COMMON]
MODULE M4 Phase 2 (spec: 03). Implement hvp.phase2 against injected interfaces (AmeClient, WorkerClient, ModelClient): role router table, context packager with the exclusions in 03 §4, manifest-to-stubs and stub validation, candidate generation (3 families, 3 strategies), gate pipeline (job builders and result parsers for the 7 gates), differential testing selection rules, oracle-suspect rule, repair ladder with progress monitor, incremental integration with frozen units, ledger signal recording.
Acceptance tests: the 7 criteria in 03 §13; selection table-driven (1 group, majority group, all differ, single passer, none); repair never changes a frozen unit's hash; ladder stops at first success and never exceeds its length; identical traceback twice forces a family change; truncated model output is regenerated once; call budget respected on a 15-unit mock project; every unit record validates against evidence_ledger.schema.json.
```

### M5 — Phase 3
```
[COMMON]
MODULE M5 Phase 3 (spec: 04). Implement hvp.phase3: UO predicate compiler and checks, traceability matrix, clean-room job plan (fresh environment, offline install, full suites, whole-repo scans, cross-unit consistency, E2E replay adapters: HTTP, message payloads, CLI golden, characterization; smoke start), deterministic archive builder and verifier, risk score exactly as 04 §4.1, flagging (threshold, top-k, monolithic, review), verdict algorithm, escalation packet builder (size-bounded) and strict review_response applier (apply to a copy, re-verify), partial delivery, report generator, feedback and library promotion/demotion hooks, audit-sampling recorder.
Acceptance tests: the 8 criteria in 04 §9; archive builder byte-identical twice, rejects ../, absolute paths, symlinks, case collisions, bombs; risk score unit tests for every term; verdict table-driven (SHIP, SHIP_WARN, ESCALATE->SHIP_WARN, BLOCK with partial); packet never exceeds limits and validates; a malicious review_response (extra fields, huge diff, path traversal in diff) is rejected.
```

### M6 — Orchestrator and interfaces
```
[COMMON]
MODULE M6 Orchestrator + UI (spec: 01 §3–7, 05 §3.4). Implement hvp.orchestrator: per-run state machine exactly as 01 §4, async scheduler with fair concurrency, budget governor with the degradation order in 01 §6, crash-safe resume from the ledger, escalation packet export/import (copy-paste friendly), CLI (submit, status, answer, import-contract, import-review, show-report), and the local web UI of 05 §1.2: the 8 screens listed there, server-rendered HTML without a JS framework, installable as a PWA, mobile-first, with loopback/private bind, allowed_cidrs, token on every request, CSRF protection and optional TLS.
Acceptance tests: every transition in the lifecycle; NEEDS_INPUT max 2 rounds; AWAITING_CONTRACT/AWAITING_REVIEW survive restart; budget degradation order; kill -9 mid-run then resume yields the same final contract/verdict with mocks; UI rejects requests without the token, from clients outside allowed_cidrs, and cross-site form posts; no endpoint can read provider keys or lease tokens; the packet copy/paste screens validate the pasted review_response live against its schema.
```

### M7 — Pilot harness
```
[COMMON]
MODULE M7 Pilot (spec: 07). Implement hvp.pilot: golden task loader (schema-validated), held-out test executor in a worker, arms A/B/C runners (B and C use AME with a single model), metric calculators with the exact definitions in 07 §4, audit recorder, flag recall/precision, confidence bounds (rule of three and normal approximation), report generator, calibration exporter that updates parameters.status.json from measured values, and a simulator-parameter export file.
Acceptance tests: metric definitions on hand-built synthetic outcomes (including edge cases); confidence bound calculations; held-out tests never visible to arm A (test by scanning prompts sent to mock models); exporter only changes status for parameters that have measured data.
```

### M8 — Hardening
```
[COMMON]
MODULE M8 Hardening (spec: 06, 07 §6). Run the full mocked end-to-end suite for the 12 scenario types; run the security suites from M1/M2; fix findings; add a threat-model traceability table (rule -> test); produce a final README with run instructions and a known-limitations list.
Acceptance tests: all earlier suites green in one command; every MUST in 06 has at least one test id listed; a planted secret in a prompt, fixture, generated code, archive and log is caught every time.
```

## 6. Review workflow

After each module: start a **review conversation** with the design owner (Claude), attach `06`, the module's spec file(s) and the module code, and ask for: (1) conformance to the acceptance criteria, (2) security review for M1/M2/M5, (3) missing tests. Fixes go back to the builder conversation as a precise list. Keep the spec read-only.

## 7. After the build

1. Run the pilot stages S0–S4 in `07`.
2. Update `parameters.status.json` from measurements; re-run the simulator ablations.
3. Only then consider new patterns, more providers, the optional layers (fresh eyes, mutation boost), or an API-mode escalation.

---

## v1.2 amendments (normative)

### A8.1 Module split (CR-015)
One builder conversation cannot deliver M1, M2, M4 or M5 as a single module (output limits, review quality). Each is split into units of **≤ 600 lines each, with its tests written first**; one conversation per unit.

| Module | Units | Status in the v1.2 reference implementation |
|---|---|---|
| M0 foundation | canonical JSON/hash, safe paths, redaction, ledger, config, schema validation | **done + tested** (`src/hvp/core`) |
| M1 gateway | M1a registry+vault · M1b selection/quotas/breakers/probation · M1c OpenAI-compatible forwarder + SSE · M1d egress profiles + onboarding wizard | **M1b done + tested** (`src/hvp/ame/router.py`); **M1c done + tested over real HTTP against fake providers**: the gateway server with SSE relay (`src/hvp/ame/gateway.py`), its client (`gateway_client.py`) and the in-process client (`client.py`); **M1a-lite done** (`keys.py`: `env:`/`file:`, not encrypted); **M1d partial** (egress `direct` and `http_proxy`; SOCKS and the onboarding wizard open) |
| M2 worker | M2a local runner/executor · M2b WSL2 transport + preflight (B1–B7) · M2c bench | **M2a done + tested** (`src/hvp/runner`); M2b, M2c open (need the laptop) |
| M3 Phase 1 | M3a retrieval · M3b slot/plan/clarify · M3c contract assembly | open |
| M4 Phase 2 | M4a gates · M4b differential · M4c oracle protocol · M4d repair ladder · M4e integration | **done + tested** (`src/hvp/phase2`) for pure units, Python and JavaScript |
| M5 Phase 3 | M5a risk/flags/verdict · M5b clean room · M5c E2E/UO predicates · M5d report | **M5a done + tested** (`src/hvp/phase3`); M5b–d open |
| M6 orchestrator/UI | M6a state machine · M6b CLI · M6c web UI · M6d PWA | **M6b minimal CLI done + tested** (`python -m hvp.cli solve`, one pure function per task, `schemas/unit_task.schema.json`); M6a, M6c, M6d open |
| M7 pilot | arms ladder + paired analysis | **simulation done** (`src/hvp/sim`); **real-provider pilot runner done and tested against fake providers** (`src/hvp/pilot.py`, `pilot/`) — never run on real models yet |
| M8 hardening | adversarial suites, soak | **sandbox suite done for the local backend**; the rest open |

### A8.2 Build the thin vertical slice first
Before M1c/M3/M5b/M6c/M8: wire `LLMClient` (09) to two real free providers via M1b, run **one pattern** end to end on **10 real tasks**, and execute the A7.1 ladder. Add a layer only if the ladder shows it earns its cost.

### A8.3 Wording improvements to every builder prompt
1. *Output limit:* "Return one file per fenced block, each ≤ 600 lines, with the path on the line above the fence; end with `HVP:END`. If you cannot finish, say which files are missing instead of truncating."
2. *Definition of done* is a command, not prose: "`pytest -q`, `ruff check`, `mypy` all pass; paste their output."
3. *Tests first*: "Write the tests from the acceptance criteria before the implementation; do not change a test to make code pass — say the test is wrong instead."
4. *Frozen files*: list the files the builder must not edit (schemas, parameters, prior modules).
5. *Honest reporting*: "List what you did not test and what you assumed."
