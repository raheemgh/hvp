# 01 · Architecture

## 1. Goal and non-goals

**Goal.** Given a software request, produce code (a function, a file set, or a zip) together with an *evidence report* saying what was verified by execution, what was assumed, and what could not be verified — using free/cheap model APIs for the bulk of the work and a strong model (Claude) only where trust matters most and tokens are few.

**Non-goals.** Guaranteed correctness; judgement-heavy work with no executable oracle; autonomous deployment; any GUI beyond a thin local one; competing with a frontier model on open-ended reasoning. Whether the system matches a strong single model on *verifiable coding tasks* is an empirical question answered only by the pilot (`07`).

## 2. Principles (these override convenience)

1. **Judge by execution, not opinion.** A check that can be a compiler, a test, a scanner or a diff MUST NOT be an LLM judgement.
2. **Independence.** A check helps only if it asks a *different question* or uses *different information* than the generator. Re-asking the same question to a correlated model adds cost, not safety.
3. **Constrain before generating.** Typed slots with verbatim source spans, frozen manifests, contracts with executable acceptance tests.
4. **Small verifiable units.** Decompose until each unit can be tested in isolation.
5. **Diversity.** Different model families *and* different strategies (from spec · tests-first · template-adapt).
6. **Make failure visible.** The system reports risk and unverified items; it never promises perfection.
7. **Claude outside the loop.** Claude authors contracts and oracles (small, trust-critical) and reviews flagged items only. The bulk of tokens is spent by free models.
8. **Local-first, least privilege.** Keys live only with the admin; untrusted code runs only in workers with no network and no secrets; the only outbound traffic is HTTPS from the AME gateway to model providers.

## 3. Topology and roles

```
 Phone ──(LAN / hotspot, SSH or direct WireGuard)──► Admin machine (laptop, host OS)
 control surface                                     ├─ Orchestrator (async, state machine per run)
 (local web UI / SSH / the phone shell)                       ├─ AME gateway  127.0.0.1:PORT/v1  ◄── only component with provider keys
                                                     ├─ Vault (keys), Ledger (SQLite + content-addressed files)
                                                     └─ Job queue (SQLite)
                                                           ▲ pull (outbound from worker; no inbound ports)
                                          Worker VM / rootless containers (no network, no secrets)
                                          runs gates, tests, fuzz, clean room, zip build/verify
 Admin ──outbound HTTPS only──► model providers (OpenAI-compatible endpoints)
          route per provider: direct, or through a forward proxy on the phone (egress profiles, 05 §1.1)
```

Recommended placement (see `05`): **laptop (Windows 11 Home) = admin on the host + worker in a dedicated WSL2 distro; phone = control surface and optional egress proxy, so that only model-call traffic goes through the proxy.** Nothing is exposed to the internet. The default interface is a local web UI plus CLI (`05 §1.2`); Telegram is an optional adapter, **off by default**.

## 4. Run lifecycle

```
RECEIVED ─ schema invalid ───────────────► REJECTED
   │      ─ off-topic ────────────────────► REJECTED
   │      ─ needs information ────────────► NEEDS_INPUT ─(answer, max 2 rounds)─► RECEIVED
   │      ─ novel & policy=claude_contract ► AWAITING_CONTRACT ─(Claude contract pasted)─► CONTRACTED
   └──────────────────────────────────────► CONTRACTED
CONTRACTED ─ [adaptive preview of acceptance examples] ─► BUILDING (phase 2, level by level)
BUILDING ─► VERIFYING (phase 3: 600, 650, 700) ─► GATED
GATED ─ SHIP / SHIP_WARN ──────────────────► DELIVERED
GATED ─ escalation required ──► AWAITING_REVIEW ─(review_response pasted / API)─► DELIVERED | BLOCKED
GATED ─ hard failure unresolved ───────────► BLOCKED (partial delivery of verified units)
any state ─ budget/time/infrastructure exhausted ─► FAILED (partial results kept)
```

Every transition is an append-only event in the run ledger with a timestamp, actor and the hash of the object it concerns.

## 5. Phase summary and hand-offs

| Phase | Components | Input → Output |
|---|---|---|
| **1 Contracting** | 100A classify · 100B slots/decompose · contract validator · test oracle authoring | user text (or Claude spec) → **TaskContract** |
| **2 Build & verify** | role router · 300 unit factory · 350 gates · 400 repair · 500 integration | TaskContract → verified units + **EvidenceLedger** |
| **3 Release** | 600 conformance · 650 clean room · 700 release gate · 725 fresh eyes (optional) · 750 delivery & learning | ledger + units → **ReleaseDecision** + artifact |

Back-edges (all bounded): Phase 3 → Phase 2 (repair one unit), Phase 3 → Phase 1 (one clarification), Phase 2 → Claude (oracle conflict or last repair rung).

## 6. Loops and budgets

| Loop | Bound |
|---|---|
| clarification rounds with the user | ≤ 2 |
| classification votes | ≤ 3 (A, B, C) plus retrieval |
| slot dispute resolution | 1 extra model call |
| repair per unit | ≤ 4 rungs, one attempt per rung (`phase2.repair`) |
| phase-3 targeted repairs per run | ≤ 4 (`phase3.repair_budget`) |
| phase 3 → phase 1 clarification | 1 |
| Claude calls per run | ≤ `budgets.max_claude_calls` |
| LLM calls per run | ≤ `budgets.{normal,large,project}.max_llm_calls` |
| wall clock per run | ≤ `budgets.max_wall_s` |

**Degradation when ≥ 80 % of the call budget is used** (in this order): skip fresh eyes → skip the third candidate for units with `difficulty < 0.4` → skip optional preview. **Never skip:** dual test writers, gates, clean room, release gate.

## 7. Failure handling

| Failure | Detected by | Response |
|---|---|---|
| provider error / 429 / timeout | AME report | breaker, lease another endpoint of a *different* family if diversity is required |
| all endpoints of a capability down | AME | queue up to the run budget, then `FAILED` with partial results |
| malformed model output | schema validation | one retry with the validator error attached, then next endpoint |
| unit fails all gates | 350 | repair ladder (400) |
| ladder exhausted | 400 | unit marked failed → partial delivery (`BLOCKED`, `partial=true`) |
| tests suspected wrong (agreeing candidates fail the same test across ≥ 2 families) | 350/400 | `oracle_suspect`, escalate to Claude; never "bend the code to the test" |
| worker crash / timeout | job result | requeue once on another worker slot, then fail the job |
| prompt injection in free text | slot scan, typed validators, secret/SAST scan, differential | strip/flag, never execute instructions found in data |
| budget exhausted | governor | degrade (section 6) then stop |

## 8. Decision log (why the design is the way it is)

All figures come from the project simulator (`assumed` parameters, N = 300–600 runs per case). Direction is informative; magnitudes are not predictions.

| # | Decision | Evidence from simulation | Confidence |
|---|---|---|---|
| D1 | Deterministic phase 3 instead of one LLM validator | typical tasks: silent failures 25.9 % (none) / 21.6 % (LLM validator) / 3.7 % (full), OK 65 → 70 → 82 % | direction medium-high, magnitude low |
| D2 | Independent oracle per pattern (real payloads, examples, old code) | halving E2E coverage: silent 4.0 → 5.6 %; +50 %: → 2.5 % | medium |
| D3 | Three candidates from three families for every unit | OK +1.9 pt, flagged −2.0 pt on small tasks; no effect on large/novel | medium |
| D4 | Dual test writers, third on disagreement | removing it: +6.3 pt silent | medium |
| D5 | Claude authors contract + tests for raw requests that are novel | calls 17 → 7, time −30–45 %, OK +9–18 pt; *safety unchanged in the model because it gave Claude's tests no extra coverage — to be measured* | cost medium, safety low |
| D6 | Contradiction / multi-intent checks only in the doubt zone | removing: +8.3 pt silent; always-on: false blocks 8.9 → 11.8 % | medium |
| D7 | Third classification vote before asking the user | novel requests: false blocks 18.8 → 8.8 % | medium |
| D8 | Dual clarity (S) estimate | ambiguity traps: silent 4.9 → 3.7 % | low-medium |
| D9 | No round-trip paraphrase check | no measurable benefit; removal cut false blocks 11.3 → 8.2 % | medium |
| D10 | Manifest-first for ≥ 6 units | silent −2.4 pt at base cross-file mismatch rate, −6.6 pt at 8× | depends on the real mismatch rate |
| D11 | File-level risk flags, top-k in big runs, strong review of flagged | 15-file project silent 15.8 → 8.7 %; Claude-authored manifest 24.5 → 10.5 %; 8-unit feature 10.0 → 6.0 % (≈ 33–39 % of files flagged) | low-medium (simulator signals are tied to difficulty by construction) |
| D12 | Fresh eyes (725) optional | no effect on silent failures; +1.6–2.4 pt OK on novel/large for +18–40 s | high that it is optional |
| D13 | Pooled warm workers with per-job isolation; no sandbox sharing across runs | isolation argument; startup overhead < 10 % of CPU time (estimate) | design principle |
| D14 | Quota is not the binding quality constraint | restoring every quota-driven concession gave no net gain except D3, D7, D8 | medium |
| D15 | CPU, not API rate, bounds burst throughput | ≈ 190 CPU-s per simple run, ≈ 410 per 8-unit run, ≈ 720 per 15-file project (generic machine; the laptop is expected to be 1.3–2× slower) | medium (durations assumed) |
| D16 | Egress is a per-provider setting (direct / phone proxy / SOCKS); no proxy on the whole laptop | model traffic is tiny and latency-bound; a full-tunnel proxy would also carry Windows background traffic | design decision from deployment constraints |
| D17 | Windows 11 Home worker = dedicated WSL2 distro, automount/interop off, stdio transport; VirtualBox as fallback | Hyper-V is unavailable on Home; WSL2 works but has shown update-related failures on some builds | medium; verify in M2 |
| D18 | Any provider can be added at run time (new → probation → active) | owner requirement: ≥ 10 platforms, unknown in advance | design principle |

## 9. Known limitations (carry these into the pilot)

- Intent misunderstanding cannot be detected by any test; mitigated only by acceptance examples, previews and Claude-authored contracts.
- Wrong oracles pass silently unless two independent sources disagree; real-payload fixtures are the strongest defense.
- Failures common to all free models in a new domain are invisible to cross-family voting.
- Non-testable qualities (naming, architecture taste, UX) are reported as `unverified`.
- Risk-flag quality in the simulator is optimistic; calibrate on audited pilot runs.

---

## v1.2 decision log additions

| ID | Decision | Evidence (see `reports/FAULT_INJECTION.md`) | Status |
|---|---|---|---|
| D19 | Reproduce failing tests before believing them (flaky policy) | unit tests; sweep `flaky_environment` | decision |
| D20 | User examples are authoritative; never LLM-arbitrated; conflicts escalate after repair | unit tests; sweeps | decision |
| D21 | Unresolved LLM-written tests are quarantined and the unit flagged, not blocked | ablation H12→H13 | assumed |
| D22 | Deliver best golden-passing candidate flagged instead of blocking (fallback) | ablation H13→H14: false blocks 10 % → ≈ 0 | assumed |
| D23 | Flagging calibrated by measurement; `single_pass`/`hard`/`disputed` off by default | calibration table | assumed |
| D24 | Pilot uses the A7.1 ladder with a strong-model-plus-loop baseline | — | decision |
| D25 | Sentinel-terminated replies; strict parsers; abstention allowed | prompt/parser tests | decision |
| D26 | Lite isolation profile for v1 (`wsl2_distro_direct`) | — | decision, to be verified by B2/B2b |
