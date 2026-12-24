# HVP — Hierarchical Verified Pipeline · Specification v1.2

**Status:** v1.2 = v1.1 design + reference implementation of Phases 2–3, prompts, AME selection, lite forwarder and CLI + fault-injection evidence (see `CHANGELOG.md`; normative amendments are the "v1.2 amendments" sections at the end of `01`, `03`, `04`, `05`, `06`, `07`, `08` and the new `09`). This package is the single source of truth. If a chat, an older Gemini document, or a builder's habit disagrees with it, this package wins. Changes go through a numbered change request (section "Change control").

**What it is:** a local-first, three-phase pipeline that turns a software request into verified code using many free (and optionally cheap paid) language-model APIs, where *correctness comes from execution and independent evidence, not from model opinion*. Claude stays **outside** the loop: it authors contracts/oracles and reviews only what the pipeline flags.

**What it is not:** it does not guarantee correct output, it does not replace judgement tasks (architecture taste, UX, ambiguous product decisions), and it has **not been validated on real tasks or real models yet** — every numeric result quoted anywhere comes from a simulation with assumed parameters or from fault injection with modelled models (see `07_PILOT_AND_CALIBRATION.md` and `reports/FAULT_INJECTION.md`).

## Reading order for a builder

1. `01_ARCHITECTURE.md` — principles, topology, lifecycle, budgets, decision log.
2. `02_PHASE1_CONTRACTING.md` → `03_PHASE2_BUILD_VERIFY.md` → `04_PHASE3_RELEASE.md`.
3. `05_AME_AND_WORKERS.md` and `06_SECURITY.md` — infrastructure and rules that override convenience.
4. `schemas/`, `patterns/`, `config/`, `examples/` — machine-readable contracts (all validated).
5. `07_PILOT_AND_CALIBRATION.md` — how assumptions get replaced by measurements.
6. `08_BUILD_PLAN_AND_PROMPTS.md` — module order and the build prompts.
7. `09_PROMPTS_AND_PARSING.md` — model-facing prompts, output contracts, strict parsers (v1.2).

## File map

| Path | Purpose |
|---|---|
| `schemas/*.schema.json` | JSON Schema (2020-12, portable subset) for every message and record |
| `schemas/common.schema.json` | shared definitions (hashes, ids, safe paths, enums) |
| `schemas/deployment.schema.json` | machine-specific settings: admin, WSL2 worker, egress profiles, UI exposure |
| `CHANGELOG.md` | accepted change requests |
| `patterns/*.json` | 7 task patterns: slots, unit skeleton, **oracle strategy** |
| `config/parameters.default.json` | every tunable value |
| `config/parameters.status.json` | per parameter: `assumed` · `decision` · `documented` · `measured` |
| `examples/*.example.json` | one valid instance per schema (also usable as test fixtures) |
| `09_PROMPTS_AND_PARSING.md` | v1.2: prompts, output contracts, parsers |
| `schemas/unit_task.schema.json` | v1.2: input of `hvp solve` (one pure function + authoritative examples) |
| `MANIFEST.sha256` | hashes of every file in this package |

## Conventions

- MUST / SHOULD / MAY follow RFC 2119.
- All hashes are lowercase hex SHA-256. All times are ISO-8601 UTC (`...Z`).
- Schemas use only: `type enum const required properties additionalProperties propertyNames items minItems maxItems uniqueItems minLength maxLength pattern minimum maximum maxProperties allOf $ref $defs`. A builder MAY use any validator; no format-specific keywords are relied upon.
- Every JSON object that crosses a module boundary MUST be validated against its schema at both ends.
- A parameter with status `assumed` is a placeholder. Code MUST read it from `parameters.default.json` (or an override file), never hard-code it.

## Glossary

| Term | Meaning |
|---|---|
| **Run** | one request processed end to end, identified by `run_id` |
| **TaskContract** | immutable, hashed output of Phase 1 (or authored by Claude); the only thing Phases 2–3 read |
| **UO** | "user overrides": constants, constraints and predicates taken verbatim from the request; immutable |
| **Unit** | smallest piece that can be verified by execution in isolation (a function, a file, a module) |
| **Oracle** | the source of truth a test is derived from (examples, API contract, reproducer, old code, recorded payloads, properties). An *independent* oracle does not come from the model that wrote the code |
| **Candidate** | one model's implementation of a unit |
| **Family** | training lineage of a model (e.g. same vendor/base). Different families are assumed less correlated in their mistakes |
| **Gate** | a deterministic check in the sandbox (parse, lint/types, signature, SAST/secrets, acceptance, property/fuzz, differential) |
| **Differential testing** | run all candidates on the same generated inputs; agreement of independent implementations is evidence, disagreement localizes a bug |
| **Clean room** | rebuild and test from the *packaged artifact* in a fresh environment |
| **Evidence Ledger** | per-run record of everything that produced or checked each unit |
| **Release gate** | decides SHIP / SHIP_WARN / BLOCK from the ledger |
| **AME** | the local gateway that leases model access (never raw keys) to every entity |
| **Worker** | a sandboxed executor that runs untrusted generated code; has no network and no secrets |
| **Admin** | the machine that runs the orchestrator, AME, vault and ledger |

## Mapping from the earlier (Gemini) documents

| Earlier name | In v1 | Note |
|---|---|---|
| 100A | **100A** Intent & classification | adds local retrieval, voting, dual S estimate |
| SP1 (LLM gatekeeper) | removed | replaced by deterministic grounding, typed validators and two-model agreement |
| UO File | `uo` section of the TaskContract | immutable, covered by `contract_sha256` |
| Shared DB | run-scoped store | SQLite + content-addressed files under `runs/<run_id>/` |
| 100Bx | **100B** Slot filling & decomposition | |
| MTV | Contract validator | schema + manifest + oracle-source checks, no LLM |
| BP / DP | unit `difficulty` and `monolithic` | |
| 200 | **Role router** | deterministic table, no LLM |
| AME | **AME gateway** | local OpenAI-compatible proxy with leases |
| S300 | monolithic-unit path | `monolithic: true`, always ≥3 candidates, always risk-flagged |
| 300 / 400 / 500 | 300 Unit factory · 350 Gates · 400 Repair · 500 Integration | |
| 600 | 600 Conformance · 650 Clean room · 700 Release gate · 725 Fresh eyes (optional) · 750 Delivery & learning | |

## Change control

1. Anyone (including a builder conversation) who finds a defect or a better idea writes a **Change Request**: id, affected files, problem, proposal, evidence (test or measurement).
2. Changes that alter a schema, a threshold, or a loop budget are accepted only with evidence and bump the version and are recorded in `CHANGELOG.md`.
3. Builders MUST NOT silently simplify the design (for example dropping dual test writers or the clean room "to save time"). If a component is too costly, raise a Change Request.
