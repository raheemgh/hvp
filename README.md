# HVP — Hierarchical Verified Pipeline

**Can several cheap language models, placed behind strict automated verification, beat a single model at writing correct code?**

This repository is the research prototype I built to answer that question, the experiments I ran on it, and the answer I got.

> **Status: concluded (December 2026).** On every head-to-head comparison I ran with real models, the pyramid did not beat its best single member. A single model with a test-and-repair loop reached the same result at lower cost. The full record is in [EXPERIMENTS.md](EXPERIMENTS.md).

## Headline results

| Question | Measured answer |
|---|---|
| Final stress test (an SMT solver in TypeScript) | Pyramid 100/100 at $0.104 · single model + repair 100/100 at $0.043 |
| Do free models behind the pipeline ship wrong code? | Phase 1: everything delivered passed hidden tests, but a single-model loop did too, with about 7× fewer calls |
| Does asking one model “what is ambiguous here?” work? | Three cheap models each flagged 5 of 5 planted ambiguities |
| Biggest quality gain found | Not more models: fixing a prompt that silently cut long specifications (as low as 22% → 100%) |
| Total recorded paid API spend | under $1 |

## How it works

```mermaid
flowchart TD
    A[Task: spec + golden examples] --> B[Workers: different model families write candidates]
    B --> C[Gates: parse, lint, forbidden calls, tests, anti-hardcoding]
    C --> D[Differential comparison and directed search for separating inputs]
    D -->|agree| F[Release gate: risk score and flags]
    D -->|split or failing| E[Repair ladder, then escalation]
    E --> F
    F --> G[Delivered / flagged for review / escalated]
```

Hidden evaluation tests never enter any model prompt.

## Engineering highlights

- **Verification by execution**, not by model opinion: untrusted generated code runs in a local sandbox (network namespaces, privilege drop, resource limits) with an adversarial test suite.
- **Provider router** with quotas, circuit breaker, probation for new endpoints, proxy egress profiles and data-sensitivity rules.
- **Spend guard**: every paid call needs a per-run and an all-time ceiling; a missing or unreadable ceiling means no spending.
- **Reproducible simulation**: 164 behaviourally distinct faulty implementations, executed for real, 3,600 runs per arm and 35 sensitivity scenarios.
- **Pre-registered criteria**: success thresholds frozen (with checksums) before results.
- **56 logged change requests**, each tied to a finding in [`spec/CHANGELOG.md`](spec/CHANGELOG.md).

## Project size

| Part | Size |
|---|---|
| Core source (`src/`) | 51 Python files, about 7,700 lines |
| Tests (`tests/`) | 49 files, about 8,800 lines, 839 tests collected |
| Benchmarks, tools, pilot harness | about 8,000 lines of Python |
| Specification | 10 numbered documents plus a change log |
| Benchmark packs | 5 (hidden tests, reference and second implementations) |
| Duration | October – December 2026 |

**Stack:** Python 3.11+, JSON Schema, a JavaScript VM runner, Linux namespaces, pytest, ruff, mypy. The final experiment adds TypeScript.

## Quick start (no API keys needed)

Linux or WSL2:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e . ruff mypy pytest
python -m pytest        # several minutes
```

## Layout

- `src/hvp/` — pipeline, gates, router, sandbox runner, simulation
- `spec/` — design documents, schemas, parameters, change log (partly in Arabic)
- `bench/` — benchmark packs used with real models
- `experiments/` — ambiguity calibration and the final stress test
- `docs/`, `reports/` — validation, simulation and fault-injection reports

## My role

I brought the initial design of the layered pipeline, set the goals, chose what to test, ran the real-model experiments on my own machine, challenged the conclusions, and decided when to stop. The code, tests and documentation were written with AI assistance (Claude). The final stress test was authored with Gemini.

## Limits

This is a research prototype, not a production system. The sandbox is a development boundary only. Real-model results come from small samples, often one run.

© 2026 Raheem. All rights reserved.
