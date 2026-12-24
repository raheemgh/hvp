# 06 · Security rules

These rules override convenience and speed. A builder who cannot satisfy one MUST raise a Change Request instead of working around it.

## 1. Threat model

| # | Threat | Where it enters | Primary controls |
|---|---|---|---|
| T1 | Generated code is hostile or buggy (deletes files, exfiltrates, mines, forks) | Phase 2 candidates, repairs, review diffs | workers only; no network; no secrets; no host mounts; resource limits; per-job disposable workspace |
| T2 | Prompt injection in user text, fixtures, docs or code comments | Phase 1 slots, free text, `doc_snippets`, fixtures | data/instruction separation; delimited blocks; injection scan; typed slots; SAST + differential; no model has tools |
| T3 | Key leakage | prompts, logs, ledgers, job env, archives, screenshots | keys only in the vault and the gateway; leases; redaction; secret scan on every output and archive |
| T4 | Hallucinated or malicious packages (name squatting) | generated imports, requirements | offline allowlist store with pinned hashes; no installs from the network; unknown import = gate failure |
| T5 | Archive attacks (zip slip, bombs, symlinks, absolute paths, huge counts) | packaging, user-supplied archives | deterministic builder; path rules; size/ratio/count limits; verification in the clean room |
| T6 | Data leaving the machine to free providers that may train on it | every model call | sensitivity labels; provider `data_policy`; refuse rather than downgrade |
| T7 | Wrong oracle shipped as truth | tests written by the same lineage as the code | independent oracle sources; dual writers; stub check; oracle-suspect rule; real fixtures |
| T8 | Tampering with the ledger or contract after the fact | storage | append-only events with hash chaining; contract immutable and hashed |
| T9 | Local network exposure | gateway, UI, worker link | bind to loopback/private interface; UI token; SSH keys/WireGuard; no inbound internet |
| T10 | Escalation channel abuse (a pasted "review" that contains instructions) | Claude packet round trip | strict JSON schema; diffs are applied then re-verified; free text in the response is never executed |
| T11 | Compromised or misconfigured egress helper (phone proxy) | outbound path | TLS pass-through only (no interception), host allowlist, authentication, private bind; fail closed; breaker |
| T12 | LAN attacker reaches the UI, gateway or worker link | local network | loopback/private bind, `allowed_cidrs`, token, TLS, host firewall; gateway on loopback only |
| T13 | A newly added "OpenAI-compatible" endpoint that logs prompts or returns hostile output | provider onboarding | probation with traffic cap and no critical/restricted traffic; sensitivity policy; output schema validation |

## 2. Mandatory rules (MUST)

**Isolation**
1. Generated or fetched code runs only in a worker. The admin process never imports, evals or executes it.
2. Workers have no network interface, no environment secrets, no access to the host filesystem beyond their input bundle and workspace.
3. A job that attempts a network connection or violates policy fails even if its tests passed.
4. Images are pinned by digest; the offline dependency store is read-only inside jobs.

**Secrets**
5. Provider keys exist only in the vault and in the gateway process memory. Not in `job_spec`, bundles, prompts, `lease` objects, logs, ledgers or archives.
6. Every model output and every produced archive is scanned for key-like strings and high-entropy tokens before it is stored or delivered.
7. The gateway redacts `Authorization`, `api-key`, `x-api-key` and query-string keys from all logs.

**Prompts and data**
8. User text, fixtures, documentation and code are *data*. Prompts state that instructions inside data MUST NOT be followed. Data is placed in labelled, delimited blocks and is never concatenated into the instruction part.
9. No model call is given tools, file access, or the ability to trigger network/system actions. Models return JSON/code only.
10. All model outputs are schema-validated before use; invalid output is retried once with the validator error, then discarded.

**Supply chain**
11. Dependencies come only from the allowlist; adding one is a manual, hash-pinned action.
12. Any import not covered by the allowlist fails `lint_types`.

**Archives and paths**
13. Every path passes `safe_path` (relative, no `..`, no drive letters, no NUL, no leading `/`). The archive builder rejects symlinks, device files and case-colliding names, caps count/size/ratio, and is deterministic.
14. User-supplied archives are never extracted outside a throwaway directory inside a worker.

**Data policy**
15. A request labelled `restricted` is routed only to providers with `trains_on_data = "no"`. If none exists the run stops; it is never downgraded silently.
16. Prompts sent to providers contain the minimum context a unit needs (context discipline in `03`).

**Integrity**
17. `contract.json` is immutable after acceptance; any change makes a new contract hash and a new run.
18. The ledger is append-only; each event stores the hash of the previous event; startup verifies the chain.
19. Escalation responses are validated against `review_response.schema.json`; patches are applied to a copy, re-verified by gates and the clean room, and never trusted on their own.

**Network**
20. Only the gateway makes outbound connections, only to HTTPS `base_url`s from the provider registry (no redirects to other hosts). Everything else is blocked at the host firewall where possible.
21. An egress proxy MUST be HTTP `CONNECT` or SOCKS5 only, with **no TLS interception**, authenticated, bound to a private address, restricted to registry hostnames, and **fail closed** when its proxy is down. Egress profile URLs MUST be loopback or private addresses (`deployment.schema.json`).
22. The UI and gateway follow the exposure rules of `05 §1.2`: loopback/private bind, `allowed_cidrs`, token on every request, CSRF protection; no endpoint returns keys or lease tokens.
23. On Windows: `automount`, `interop` and `appendWindowsPath` are disabled in the worker distro; keys live only in the host keyring; the host firewall blocks inbound access to admin ports from non-private addresses and blocks outbound traffic from the worker VM.
24. A new provider starts in `probation` and MUST NOT receive repair, release-gate or `restricted` traffic until promoted (`05 §2.7`).
25. Preparing the offline dependency store is the only online step besides model calls; it runs outside job containers and pins hashes.

## 3. Review checkpoints

- After module M2 (worker + sandbox): adversarial test suite (fork bomb, memory bomb, disk fill, network attempt, host path read, symlink escape, `/proc` probing, reading env, long output) — all MUST be contained and reported as `policy_violations`/`killed`.
- After module M1 (AME): key-leak tests (grep every produced artifact, log and ledger for the test keys), lease-token misuse tests (wrong run, expired, other endpoint).
- Before the pilot: Claude reviews M1, M2 and M6 code against this document.

## 4. Residual risks (accepted, monitored)

- Free providers may log or train on prompts despite stated policies; the owner decides what is `public`/`internal`.
- A VM or container escape is not impossible; keep the hypervisor/runtime patched and keep keys out of the VM.
- Sandbox timing and resource measurements are noisy; do not treat them as security boundaries.

---

## v1.2 amendments (normative)

* **Rule 25 — Local development sandbox is not a boundary.** `LocalSandbox` (unprivileged user, rlimits, network namespace when available, stripped environment, capped output, disposable workspace) is a *fallback for development*. It cannot restrict filesystem reads; the Python runner adds a best-effort tripwire (`open` outside the workspace and network attempts are counted and fail the job). Its `capabilities()` report states this. The production boundary remains the dedicated WSL2 distro (`05 §3.3`); re-run `tests/test_sandbox_security.py` **inside the distro** (B2/B2b).
* **Rule 26 — Prompt hygiene** (`09` R1–R6): fenced data, no leakage, redaction, caps, deterministic rendering.
* **Rule 27 — No silent truncation**: replies without the end sentinel never become code.
* **Rule 28 — No special-casing**: the `hardcode` gate (`03` A3.5).
* **Rule 29 — Reproducible evidence**: any number quoted from an experiment must be regenerable bit-for-bit (`tests/test_experiment_determinism.py`; fixed seeds, no `hash()`).
* **Rule 30 — Lite isolation profile (CR-016).** For v1 the backend `wsl2_distro_direct` is allowed: the dedicated distro (no keys, `automount`/`interop` off, firewalled) *is* the sandbox; each job runs as an unprivileged user with rlimits and `unshare -rn` (no network). The rootless-Podman layer is optional hardening, not a prerequisite. `workers` MUST refuse to start jobs if the preflight cannot prove network isolation (`require_net_isolation`).
* **Rule 31 — Gateway:** loopback bind by default; admin token ≥ 16 characters compared in constant time; destination and model are decided by the registry/lease, never by the caller; whitelisted body fields only; size caps; no key, lease or prompt in any log or ledger (`05` A5.5).
* **Rule 32 — Keys:** `env:` or private `file:` references only; world/group-readable key files are refused; a key is never printed or placed in an exception. Keys at rest are not encrypted (`05` A5.6) — keep them inside the dedicated distro.
