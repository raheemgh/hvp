# 09 — Model-facing prompts and reply parsing (v1.2, normative)

Reference implementation: `src/hvp/prompts/` (templates, strict parsers) and `src/hvp/phase2/llm_client.py` (adapter). Tests: `tests/test_prompts.py`, `tests/test_llm_client.py`. **Prompt wording changes require a change request and a re-run of those tests**; the effect of wording on real models is *unmeasured* until the pilot (`07` arm P1 vs P2).

## 1. Design rules (each is enforced by a test)

| # | Rule | Why | Test |
|---|---|---|---|
| R1 | Untrusted text (specs, code, evidence) appears only inside **content-addressed data fences** `<<<DATA label id=H>>> … <<<END H>>>` where `H` = first 12 hex of SHA-256 of the content. The prompt states that fenced text is data, never instruction. | content cannot close its own fence (an attacker cannot know `H` before writing the text) | hostile spec cannot close/forge a block |
| R2 | Candidate prompts contain **only the user's authoritative examples**. LLM-written tests, hidden tests, other candidates' code and any key never appear. Repair prompts additionally show the *failing* cases. | no anchoring on possibly wrong tests; no leakage; independence of candidates | `test_candidate_prompts_never_leak_generated_tests` |
| R3 | One output contract per role: exactly one fenced block, last line inside it is the **end sentinel** (`# HVP:END` / `// HVP:END`). A reply without it is `truncated` and regenerated once. | a parse gate accepts many truncated files (a valid prefix of a file); the sentinel detects every cut point | `test_every_possible_cut_of_a_reply_is_detected_as_not_ok` |
| R4 | Every long piece of evidence has a hard cap with head+tail truncation and an explicit omission marker (spec 6000 chars, failing cases ≤ 8, packet ≤ 24 000 chars). | free models have small contexts | size-cap tests |
| R5 | A model may **abstain** (`UNSURE`) or **dispute** a test (`HVP:TEST_WRONG <id>: <reason>`) instead of guessing. Malformed replies are treated as abstention / `unknown`, never repaired by guessing. | a wrong oracle costs more than a gap | parser tests, garbage fuzz (1500 strings) |
| R6 | Rendering is deterministic (same inputs → identical text) and carries `[prompt <version>]`. | reproducibility, caching, diffing | determinism test |

Secrets are redacted from every prompt (`core/redact.py`) before fencing.

## 2. Roles

| Role | Function | Output contract |
|---|---|---|
| candidate | `candidate_prompt(unit, spec, strategy)` — strategies `from_spec`, `tests_first`, `template_adapt` | one code block + sentinel |
| repair | `repair_prompt(...)` — current code, ≤ 8 failing cases as `input / expected / got`, gate errors, diverging inputs; instructs *root cause, no special-casing, keep signature*; offers the dispute line | code block + sentinel **or** one `HVP:TEST_WRONG` line |
| test inputs | `test_inputs_prompt` — **≥ 14 inputs, ≥ 40 % boundary/degenerate/invalid**, no expected values | JSON lines + `HVP:END` |
| test answers | `test_answers_prompt` — blind expected values from the **spec only**; `UNSURE` allowed | `<n>: {"ok":…}` / `{"exc":…}` / `UNSURE` + `HVP:END` |
| arbiter | `arbiter_prompt` — "several implementations disagree with this test; decide from the spec only, ignoring how many agree" | `VERDICT: KEEP` / `FIX {json}` / `UNKNOWN` + `HVP:END` |
| Claude packet | `claude_packet(...)` — self-contained escalation for manual paste (spec, authoritative examples, best code, failing evidence, what was tried); asks for `CODE_FIXED | EXAMPLE_WRONG | SPEC_AMBIGUOUS` | free text with one code block |

## 3. Why these words (and what is not claimed)

* "Decide from the spec only, ignoring how many agree" targets finding F-2 (`03` amendment A3.3): agreement between models is also what a *shared* mistake looks like.
* "≥ 14 inputs, ≥ 40 % boundary" is the wording-level lever on oracle quality; the fault-injection sweep `prompt_effect` shows the *mechanism* (more and edgier tests) on the modelled writers. Whether real models follow the instruction is a pilot question.
* "Do not special-case the example inputs" is backed by a deterministic gate (`03` A3.5), because instructions alone are not enforcement.

## 4. Test-writer protocol (unchanged in spirit, tightened)

Two writers of different families propose inputs; **both answer the union blind**; agreement → test; disagreement → third writer arbitrates (must match one of them) → else dropped; if both abstain → dropped; if exactly one answered, the arbiter must side with it. Gaps are accepted; guesses are not.
