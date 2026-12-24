# 05 · AME gateway, workers and deployment (v1.1)

## 1. Deployment — who does what

Facts given by the owner: phone (control surface; runs the proxy when needed) and a consumer laptop. Existing projects are cloud-hosted; no local load test has been run. Everything must stay local; the only internet use is outbound calls to model APIs (plus one-time preparation of the offline dependency store, section 3.2).

| Role | Placement | Why |
|---|---|---|
| **Admin** (orchestrator, AME gateway, vault, ledger, queue, UI server) | **Laptop, Windows host** | stable power/network, light async process (~0.3–0.5 GB); keys in Windows Credential Manager (OS keyring), outside the worker VM |
| **Worker** (runs untrusted generated code) | **Dedicated WSL2 distro** (Hyper-V is not available on Windows 11 Home) with rootless Podman/Docker Engine inside; fallback: VirtualBox VM | boundary between untrusted code and the keys; details in 3.3 |
| **Control surface** | **Phone** | local web UI (section 1.2), SSH from the phone shell; also the place where Claude packets are copied from/to |
| **Egress helper (optional)** | **Phone** | forward proxy so that only model-call traffic goes through the proxy (section 1.1) |

Why the phone is not the admin: Android may freeze or kill long background processes, networks change, battery/thermal limits; a multi-minute run must not depend on a phone app staying alive. The phone is still a useful *egress helper* because it only has to forward short HTTPS tunnels while plugged in.

### 1.1 Network and egress

**Facts that shape the design.** A run exchanges tens to a few hundred KB of text with providers (the ledger example: ~42 K tokens in / ~11 K out), so the proxy/proxy path is **latency-bound, not bandwidth-bound**. The two real problems are: (1) a full-tunnel proxy on the laptop also carries Windows' heavy background traffic; (2) that background traffic competes with API calls on the same uplink.

| Option | Description | Verdict |
|---|---|---|
| **A. Phone as egress proxy** | the gateway sends provider traffic through a forward proxy running **on the phone**, whose proxy is on; the laptop never runs a proxy | **default** |
| **B. proxy on laptop, split tunnel** | per-app (gateway process only) or per-destination routing in the proxy client | fallback if the phone is unreliable and the proxy client supports it |
| **C. Full-tunnel proxy on laptop** | everything through the proxy | not recommended: slows every Windows download/update and the API calls |

**Option A requirements (MUST).**
- Proxy kind: HTTP `CONNECT` (or SOCKS5) — it only tunnels TLS; **no TLS interception**, so the phone never sees keys, prompts or code. It listens on the phone's private LAN address only, requires authentication, and allows only the hostnames of providers in the registry (generated list).
- Phone: proxy set to *always-on with kill switch* so the proxy **fails closed** (no proxy → no traffic, never a direct leak); wake lock for the proxy process; battery optimization disabled for it; plugged in during runs.
- Laptop and phone on the same Wi-Fi (or the phone's hotspot / USB tethering if the laptop has no other network). Many Android proxy apps do not route hotspot/tethered traffic through the tunnel, which is why the proxy runs on the phone itself instead of relying on tethering — verify with your proxy app.
- The gateway selects the route per provider from `deployment.egress` (`schemas/deployment.schema.json`): profile kinds `direct`, `http_proxy`, `socks5`; `fail_closed` per profile; health probe every `ame.egress.health_interval_s`. A provider reachable without proxy SHOULD use `direct` (faster, avoids shared proxy exit IPs that providers may rate-limit or block). Decide per provider by testing direct first.
- If the proxy is down: providers bound to it are marked unavailable by the breaker; runs queue or degrade; the gateway never silently reroutes a `fail_closed` provider.
- Check each provider's terms: some restrict regions or proxy use and may suspend accounts; a suspended key silently removes capacity.

**Windows hygiene during runs (recommended, user-side).** Set the connection to *metered*; pause Windows Update for the working period; turn off Delivery Optimization sharing and cap its bandwidth; pause OneDrive sync; disable background Store updates; find other heavy talkers in Resource Monitor › Network. Keep the repository and all job data inside the WSL2 ext4 filesystem, not on `C:\` mounts.

### 1.2 Local interface (replaces Telegram as the default)

A small **web UI served by the admin** plus a **CLI**; Telegram stays an optional adapter (`deployment.adapters.telegram.enabled=false`; if enabled it uses an egress profile like any provider).

Screens (server-rendered HTML, no JS framework, installable as a PWA, mobile-first):
1. **New request** — text, optional files/examples/recorded payloads, entry mode (raw / import a Claude contract).
2. **Run** — state, timeline of events, calls used vs budget, cancel.
3. **Needs input** — specific questions with allowed values and quoted text; answer buttons.
4. **Contract preview** — 3 acceptance examples + assumption list; approve / edit.
5. **Escalation** — "copy packet" button; paste box for the strict-JSON review response with live schema validation.
6. **Result** — verdict, flagged files with 1–2 manual checks each, verified/assumed/unverified report, download artifact, SHA-256.
7. **Health** — providers, breakers, quotas, egress profiles, worker status, canary results.
8. **Providers** — registry editor and the "add provider" wizard (section 2.7).

Exposure rules (MUST): bind only to loopback or a private address (`ui.bind`); `ui.allowed_cidrs` restricts clients to the phone; a token (`ui.token_ref`) is required on every request; CSRF protection; no endpoint returns keys or lease tokens; TLS `self_signed` or `provided` is recommended on Wi-Fi. Safest alternative: bind to `127.0.0.1` and reach it from the phone through an SSH port-forward.

## 2. AME gateway

AME is a **local OpenAI-compatible proxy** (`http://127.0.0.1:PORT/v1`). No other component holds a provider key. Entities obtain a **lease** and call the gateway with the lease token; the gateway injects the real key, applies the provider's egress profile, and forwards upstream.

### 2.1 Lease protocol

1. Entity sends `lease_request` (`schemas/lease_request.schema.json`): `capability`, `count`, `require_distinct_families`, `exclude_families`, `min_context_tokens`, `sensitivity`, `priority`, `latency_class`.
2. AME selects endpoints (2.2) and returns `count` `lease` objects (`schemas/lease.schema.json`): loopback `gateway_base_url`, opaque `lease_token`, `provider_id`, `model_id`, `family`, limits, `data_policy`, `expires_at`.
3. Entity calls `POST {gateway_base_url}/chat/completions` with `Authorization: Bearer <lease_token>`. The gateway validates token → lease → run → quota, forwards, returns or streams the response.
4. Entity sends `lease_report` (`schemas/lease_report.schema.json`): outcome, latency, tokens, `schema_valid`, and later `downstream_result` (accepted / rejected_by_gate / rejected_by_vote).

A lease token is useless outside the gateway, expires (`ame.lease_ttl_s`), and is bound to one run and one endpoint. Raw keys never appear in leases, logs, prompts, ledgers, jobs or worker environments.

### 2.2 Selection policy (in order)

1. **Hard filters:** provider `state` and model `status` allow traffic (`probation` only within its traffic cap, section 2.7); capability supported; context ≥ request; `sensitivity` allowed by the provider `data_policy` (`restricted` → only providers with `trains_on_data = "no"`; if none exists the request is refused, never downgraded); not excluded; circuit breaker closed; egress profile healthy (or not `fail_closed`); quota remaining (rpm/rpd/tpm/tpd, with reset rules).
2. **Diversity:** when `require_distinct_families`, return endpoints from distinct families; if impossible, return fewer and say so (the caller decides whether to proceed).
3. **Priority reservation:** `ame.reserve_fraction_p0` of each endpoint's capacity is held for `P0`/`P1` calls (repair, release gate, escalations).
4. **Score:** measured pass rate for the (model, capability) pair (EWMA over `downstream_result` and gates, `ame.ewma_alpha`) × headroom × latency fit; ties → least recently used. Before enough data exists, use priors from the registry.
5. **No hedging** (duplicate requests) by default; it burns quota.

### 2.3 Quotas, breakers, health

- Token buckets per (provider, model) from registry limits; daily counters reset by `reset` policy; 429 with `Retry-After` pauses the endpoint.
- Circuit breaker: `ame.breaker.failures` failures in `window_s` → open for `open_s`, then half-open with one probe.
- **Capacity is accounted per provider and per `account_group`.** Do not assume extra accounts add capacity: some providers state that limits are enforced globally and some terms forbid multiple accounts. Record `multi_account_allowed`; prefer adding distinct providers.
- **Canary:** every `ame.canary_interval_h` hours run a tiny fixed task set per active model (JSON validity, a 3-line function with tests); update `canary.pass_rate`; demote or disable on drops; detect model removal (404) and mark `removed`.
- Model churn is expected: capability → model mapping is data, never code.

### 2.4 Vault and secrets

Keys in the OS keyring (Windows Credential Manager) or an encrypted file unlocked at admin start; referenced by `key_ref`. Never on workers, never in prompts or job env (`job_spec.env` rejects names containing KEY/TOKEN/SECRET/PASSWORD/CREDENTIAL). Logs are redacted (tokens, keys, Authorization headers).

### 2.5 Provider registry

`schemas/provider_registry.schema.json`. Per provider: `base_url`, `account_group`, `key_ref`, `state` (`new` · `probation` · `active` · `disabled`), `egress_profile`, models (`family`, context, features, capabilities, limits, reset policy, `status`), `data_policy`, `multi_account_allowed`, terms notes. Unknown values stay `unknown`/`null`. The example file contains placeholders, not real limits. **The engine MUST work with any number of providers (≥ 1) and any OpenAI-compatible API without code changes.**

### 2.6 Data sensitivity

Every request has `sensitivity`: `public`, `internal`, `restricted`. Client code or secret-bearing material is `restricted` and MUST NOT go to providers whose policy allows training on inputs or is unknown. With no qualifying provider the run stops with an explanation rather than leaking.

### 2.7 Adding a provider without code changes (onboarding and probation)

1. Owner (or UI wizard) enters `base_url`, `key_ref`, `account_group`, `egress_profile`; state = `new`.
2. **Probe:** `GET /models` (if available) lists models; unknown families are assigned manually or by a mapping table; limits are read from documentation or from rate-limit response headers when present; anything unknown gets the conservative default `ame.probation.default_rpm_unknown`.
3. **Canary:** run the canary set per model (JSON validity, small coding task with tests, instruction-following check). State → `probation` if it passes `ame.probation.min_canary_pass_rate`, else `disabled`.
4. **Probation:** the provider may receive at most `ame.probation.traffic_cap_fraction` of traffic and only for non-critical priorities (`P2`/`P3`, never repair or release gate).
5. **Promotion:** after `ame.probation.promote_after_successes` gate-verified successes with a healthy error rate → `active`. Any breaker open + canary drop → back to `probation` or `disabled`.
6. All transitions are ledger events.

## 3. Workers

### 3.1 Protocol (pull-based; no network required)

Admin enqueues `job_spec` rows (`schemas/job_spec.schema.json`) in SQLite. A worker agent inside the sandbox environment leases a job with a visibility timeout, obtains the **content-addressed input bundle** (`bundle_sha256`), executes, returns outputs, and answers with `job_result` (`schemas/job_result.schema.json`). Transport `deployment.worker.transport`: **`stdio_pipe`** (default on Windows: the admin starts the worker with `wsl.exe` and exchanges length-prefixed JSON frames over stdin/stdout, so the sandbox needs no network at all) or `loopback_tcp`. Jobs are idempotent; an identical `cache_key` returns the cached result. A job whose result has `network_attempts > 0` or non-empty `policy_violations` is failed regardless of exit code.

### 3.2 Sandbox requirements (MUST)

- Rootless container per job inside the worker environment; image pinned by digest; read-only root filesystem; writable tmpfs/overlay workspace created per job and destroyed after.
- **No network** inside job containers; no host mounts; no environment secrets; no access to the user's home or Windows drives.
- Limits: CPU cores, memory, wall time, PIDs, disk (`workers.limits`), output size caps; kill on exceed.
- Default seccomp profile, dropped capabilities, `no-new-privileges`, no privileged mode, no device access.
- Dependencies only from the **offline allowlist store** (wheels/npm cache with pinned hashes). Preparing the store is the one allowed *online* step: do it once, outside job containers (for example through the same egress), verify hashes, then freeze it read-only. A package not in the store is a job failure, never fetched.
- Warm pool: the container or worker may be reused **within the same run** to keep installed dependencies; **never across runs** with writable state.
- Worker output is untrusted data: parsed, size-capped, never executed or interpreted as instructions.

### 3.3 Windows 11 Home: WSL2 worker (decision D1 resolved)

Hyper-V is not available on Windows 11 Home; WSL2 works there. The worker lives in a **dedicated distro** (for example `hvp-sandbox`, created from a clean root filesystem — not the owner's everyday distro):
- `%UserProfile%\.wslconfig` (applies to all WSL2 distros): `[wsl2]` with `memory=3GB`, `processors=4`, `swap=2GB` (WSL2's default is about half of RAM, ≈ 4 GB here, which leaves Windows too little). Re-measure in the hardware check.
- Inside the distro, `/etc/wsl.conf`: `[automount] enabled=false`, `[interop] enabled=false`, `appendWindowsPath=false` — so the sandbox cannot see `C:\` or start Windows programs. `deployment.worker.wsl` MUST carry these three as `false`.
- Networking: prefer `stdio_pipe` and no network for job containers (`--network none`). The WSL2 VM itself may still have a NAT interface by default; block its outbound traffic with a Windows firewall rule for the WSL virtual adapter, or disable networking if the installed WSL version supports it — **verify in M2** and record the result in `deployment.worker.wsl.networking`.
- Runtime inside: rootless Podman (preferred) or Docker Engine. Avoid Docker Desktop (extra RAM and background processes).
- Keep all job data on the distro's ext4 filesystem; never on `/mnt/c`.
- **Known fragility:** some Windows 11 Home builds have shown WSL2 failures after updates (errors such as "WSL2 is not supported with your current machine configuration"). Keep a `wsl --export` backup of the distro, test the worker after every Windows update, and keep the `virtualbox` backend as a fallback (Home-compatible, slower).

### 3.4 Admin process and state

One admin service: async orchestrator + AME + queue + UI server. State under `deployment.admin.data_dir`: `hvp.db` (SQLite WAL: runs, events, leases, quotas, jobs, canary), `runs/<run_id>/` (`contract.json`, `ledger.jsonl` append-only with hash chaining, `artifacts/` content-addressed, `escalation/`, `report.md`). Single writer; backups are file copies of a stopped or checkpointed DB.

## 4. Hardware check and sizing

### 4.1 Estimate before measuring

The simulator assumed generic sandbox durations. A low-power 6-core laptop with WSL2 and a 3 GB VM cap will probably be **1.3–2× slower** under sustained load (assumption; the exact Ryzen 5 model is unknown, 7535U-class parts run at 15–28 W and throttle). CPU seconds per run: simple 250–380, bug fix 200–300, 8-unit feature 530–820, 15-file project 940–1440.

| Worker slots | simple runs/h | 8-unit runs/h | 15-file projects/h | 20 simultaneous simple |
|---|---|---|---|---|
| 1 (start here) | 9–15 | 4–7 | 2.5–4 | ≈ 80–130 min |
| 2 (only if B4 passes) | 19–29 | 9–14 | 5–8 | ≈ 40–65 min |

A lone simple run on an idle machine: roughly 3–5 minutes (estimate). Interactive use of the laptop at the same time lowers all numbers. If the laptop proves too slow, options are: caching, a lower `workers.limits`, or a small VPS you control as an extra worker (it leaves "local-only" and needs a Change Request).

### 4.2 Hardware check (about 45 minutes, before building M2)

Run these by hand on the laptop and report the numbers:

| # | Check | Look for |
|---|---|---|
| B1 | Install the dedicated WSL2 distro; set `.wslconfig` and `wsl.conf` as in 3.3; run `free -m` inside | VM memory ≈ 3 GB; `/mnt/c` not accessible; `cmd.exe` not runnable |
| B2 | Install Podman (or Docker Engine) rootless; start a container with `--network none` and try to reach the internet | start time; network attempt fails |
| B3 | Run a sample project's test suite (50–100 tests) 3 times; also `ruff` + `mypy` on ~5 K lines | wall time per run |
| B4 | Run two of B3 in parallel | slowdown vs one; peak memory; any swap or OOM |
| B5 | Repeat B3 in a loop for 10 minutes while watching temperatures and CPU clock (for example HWiNFO) | time drift = throttling |
| B6 | Check whether the WSL2 VM can reach the internet and apply the firewall rule | blocked |
| B7 | Resource Monitor › Network while idle for 10 minutes | background top talkers; apply the hygiene list |

Record results in `deployment.worker.concurrency`, `workers.limits` and the digital-twin parameters (`07 §9`).

---

## v1.2 amendments (normative)

* **A5.1 Reference implementation of the selection engine** (`src/hvp/ame/router.py`, tests `tests/test_ame.py`): hard filters (capability, context, excluded families/endpoints, provider and model status, data sensitivity), token-bucket RPM and UTC-day RPD quotas, reserve for P0/P1, circuit breaker with a single half-open probe, `Retry-After` pauses that never trip the breaker, probation capped to non-critical priorities and a traffic fraction, canary transitions, EWMA of *downstream* acceptance, lease binding to one run and TTL. `restricted` data never downgrades: `NoQualifyingProvider` stops the run.
* **A5.2 Forwarder (lite)** (`src/hvp/ame/client.py`): lease → authorize (quota) → HTTP → report. In the lite profile `key_ref` is `env:NAME`; the key is read at call time, sent only in the `Authorization` header and never logged or returned. Availability beats diversity: if the preferred family has no usable endpoint, any family is used and the pipeline records the weaker agreement. Endpoints that already failed during a call are skipped (rotation), so one failing provider cannot starve a call.
* **A5.3 JavaScript worker**: `src/hvp/runner/js_runner.js` (see `03` A3.4).
* **A5.4 Isolation profile**: `wsl2_distro_direct` (see `06` rule 30) is now an allowed `worker.backend`.
* **A5.5 The API distribution server (gateway)** — `src/hvp/ame/gateway.py`, tests `tests/test_gateway.py`, `tests/test_gateway_processes.py`. A local HTTP server in front of all providers. Callers hold only a **lease token**.
  * `GET /healthz` (open) · `GET /admin/status` and `POST /admin/lease` (admin token) · `POST /v1/chat/completions` (lease token + `X-HVP-Run`; OpenAI-compatible; `stream: true` is relayed chunk by chunk) · `POST /v1/feedback` (downstream acceptance → EWMA) · `GET /v1/models` (the leased model only).
  * The gateway validates lease → run binding → TTL → quota, adds the provider key, forwards, and reports the outcome to the AME (`429` → pause with `Retry-After`; 5xx/timeouts → breaker; local quota exhaustion → `429` without touching the provider).
  * **Hardening:** loopback bind unless `allow_remote`; admin token ≥ 16 chars, constant-time comparison; the upstream URL always comes from the registry (callers cannot choose a destination); the model name is forced to the leased one; only whitelisted body fields are forwarded (`messages`, `temperature`, `top_p`, `max_tokens` capped, `stop`, `stream`, `seed`, penalties, `response_format`); request size cap; unexpected errors never leak internals; leases appear in the ledger only as 6-character prefixes; keys never appear in responses, logs or ledgers.
  * "Distributed" means **distributed across providers, keys and models** (health-, quota- and quality-aware). It is one process on one machine by design (single owner); a second gateway node is not specified.
* **A5.6 Key store** — `src/hvp/ame/keys.py`. `key_ref` is `env:NAME` or `file:NAME`. File keys live in `~/.hvp/keys` (directory 0700, files 0600); a key file readable by group/others is refused; names are validated; values are never printed (`hvp key add NAME` reads them with a hidden prompt). **Not encrypted at rest** — the protection is the OS user and file mode of the dedicated distro.
* **A5.7 Egress profiles** — `provider.egress_profile` names an entry of the gateway's `--egress` JSON: `{"type": "direct"}` (explicitly ignores ambient proxy variables) or `{"type": "http_proxy", "url": "http://host:port"}` (e.g. a proxy running on the phone). SOCKS needs a third-party dependency and is **not** implemented; an unsupported type fails closed with `502 egress_unsupported`.
* **A5.8 Gateway client** — `src/hvp/ame/gateway_client.py`: lease → call → rotate to another endpoint on failure; the solving process needs only the admin token. `hvp solve --gateway URL` uses it; verified with the gateway and the solver as **separate OS processes** where the solver's environment contains no provider key.
* **A5.9 Catalog and probe** — `src/hvp/ame/catalog.py`, `src/hvp/ame/probe.py`, bundled `catalog_snapshot.json` (distilled from the public list `mnfst/awesome-free-llm-apis`). `hvp registry build` turns the catalog into a registry: families are inferred from model ids (the same family across providers counts once for diversity), limits are parsed and rounded **down**, unknown `rpm` becomes 5, providers needing identity verification or a non-commercial licence are **excluded with the reason printed**, `base_url`s that the catalog lists in native form are **adjusted and flagged**, and every endpoint starts as `probation`. `hvp probe` then runs three micro-tasks per endpoint through the real path (lease → HTTP → output contract → gates) and sets `active` (≥ 2/3) or `disabled`, writing the canary pass rate. The catalog is a source of *claims*; the probe is the arbiter. Providers that declare no training opt-out are marked `trains_on_data: yes/unknown`, so `restricted` data never reaches them.
* **A5.10 Keyless endpoints** — `key_ref: none:` sends no `Authorization` header (anonymous free tiers). Data sent to such endpoints must be treated as public.
