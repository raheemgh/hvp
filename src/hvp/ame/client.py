"""ChatClient: the OpenAI-compatible forwarder used by the CLI (M1c-lite). It asks the AME for a lease, authorizes it
(quota), calls the provider with the key read from an environment variable, and reports the outcome back to the AME.

Keys: provider `key_ref` is `env:NAME` in the lite profile; the key is read at call time, sent only in the Authorization
header, and never logged, stored, returned or included in exceptions (errors are redacted)."""
from __future__ import annotations

import contextlib
import http.client
import json
import math
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

from hvp.core.redact import redact_text

try:
    import fcntl
except ImportError:  # not POSIX: the ledger is then kept without cross-process locking
    fcntl = None  # type: ignore[assignment]

from .router import AME, LeaseError

HttpPost = Callable[[str, dict[str, str], bytes, float], tuple[int, Mapping[str, str], bytes]]


def _post_once(url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, Mapping[str, str], bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - https/http URLs come from the owner's registry
            return r.status, dict(r.headers.items()), r.read(2_000_000)
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers.items()), e.read(200_000)


def urllib_post(url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, Mapping[str, str], bytes]:
    """`timeout` bounds every socket operation (urllib) AND, since CR-040, the WHOLE call. urllib alone does not: a provider that keeps the
    connection alive with a byte now and then (a slow reasoning request behind a keep-alive proxy) makes one call last far beyond the timeout. The
    call runs in a daemon thread; when the deadline passes it is abandoned (the provider may still bill it; the thread ends with its own socket)."""
    box: dict[str, Any] = {}

    def work() -> None:
        try:
            box["ok"] = _post_once(url, headers, body, timeout)
        except BaseException as e:  # noqa: BLE001 - handed to the caller below, unchanged
            box["err"] = e

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        raise TimeoutError(f"the call exceeded its total deadline of {timeout:.0f}s (the provider kept the connection open)")
    if "err" in box:
        raise box["err"]
    return box["ok"]


class ProviderUnavailable(Exception):
    pass


def call_timeout_s(env: Mapping[str, str] | None = None, default: float = 90.0) -> float:
    """Per-call read timeout in seconds: HVP_CALL_TIMEOUT_S if it is a positive number, else the default (90)."""
    try:
        v = float((env if env is not None else os.environ).get("HVP_CALL_TIMEOUT_S") or default)
    except ValueError:
        return default
    return v if v > 0 else default


class SpendConfigError(ValueError):
    """A spend-ceiling setting is malformed. Never swallowed into "no ceiling": a typo must stop the run, not lift the protection."""


def _ceiling_from(raw: str | None, name: str) -> float | None:
    """None only when the variable is unset or empty. A number >= 0 is a ceiling (0 = nothing may be spent). Anything else is an error."""
    if raw is None or raw.strip() == "":
        return None
    try:
        v = float(raw)
    except ValueError:
        raise SpendConfigError(f"{name}={raw!r} is not a number (write it with a dot, e.g. 0.80)") from None
    if not math.isfinite(v) or v < 0:
        raise SpendConfigError(f"{name}={raw!r} must be a finite number >= 0 (0 forbids every paid call)")
    return v


def spend_cap_usd(env: Mapping[str, str] | None = None) -> float | None:
    """Per-run spend ceiling in USD for paid endpoints: HVP_MAX_SPEND_USD. Unset or empty = None, 0 = no paid call at all,
    a malformed value raises SpendConfigError (CR-028)."""
    return _ceiling_from((env if env is not None else os.environ).get("HVP_MAX_SPEND_USD"), "HVP_MAX_SPEND_USD")


class SpendCapReached(Exception):
    """The configured spend ceiling would be exceeded. Deliberately NOT a ProviderUnavailable: nothing may fail over or retry past it."""


class SpendTracker:
    """Thread-safe USD ledger for PAID endpoints only. A call reserves its worst case before it is sent and is refused with
    SpendCapReached if the per-process ceiling (`cap_usd`) or the all-runs ceiling (`total_cap_usd`, kept in `ledger_path` and shared by
    every process that uses the same file) would be crossed. A free endpoint (worst case 0) is never limited or counted.
    A call that never produced a reply (timeout, reset) counts as 0 here: keep a credit limit on the provider key as the final backstop.
    Fail closed (CR-028/029): with no ceiling at all a paid call is refused, and an unreadable ledger blocks paid calls instead of reading as $0."""

    def __init__(self, cap_usd: float | None = None, *, total_cap_usd: float | None = None, ledger_path: str | Path | None = None) -> None:
        self.cap_usd, self.total_cap_usd = cap_usd, total_cap_usd
        self.ledger_path = Path(ledger_path) if ledger_path else None
        self.spent_usd, self._reserved = 0.0, 0.0
        self._lock = threading.Lock()

    @contextlib.contextmanager
    def _flock(self) -> Iterator[None]:
        if self.ledger_path is None or fcntl is None:
            yield
            return
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with self.ledger_path.with_suffix(".lock").open("a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)

    def total_usd(self) -> float:
        """All-runs total from the ledger file (this process's spending when no ledger is kept). A missing file is a first run (0.0);
        a file that exists but cannot be read raises SpendCapReached, because guessing 0 would silently lift the total ceiling."""
        if self.ledger_path is None:
            return self.spent_usd
        try:
            return float(json.loads(self.ledger_path.read_text(encoding="utf-8"))["total_usd"])
        except FileNotFoundError:
            return 0.0
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise SpendCapReached(f"spend ledger {self.ledger_path} is unreadable ({type(e).__name__}); paid calls are blocked until you "
                                  "inspect or repair it") from None

    def reserve(self, worst_case_usd: float) -> None:
        if worst_case_usd <= 0:
            return  # free endpoint: no ceiling applies to it, ever
        if self.cap_usd is None and self.total_cap_usd is None:
            raise SpendCapReached("paid call refused: no spend ceiling is configured (set HVP_MAX_SPEND_USD and HVP_TOTAL_SPEND_USD; 0 forbids paid calls)")
        with self._lock, self._flock():
            if self.cap_usd is not None and self.spent_usd + self._reserved + worst_case_usd > self.cap_usd + 1e-12:
                raise SpendCapReached(f"spend cap ${self.cap_usd:.4f} reached (spent ${self.spent_usd:.4f}, in flight ${self._reserved:.4f}, "
                                      f"next call worst case ${worst_case_usd:.4f}); stopping")
            if self.total_cap_usd is not None and self.total_usd() + self._reserved + worst_case_usd > self.total_cap_usd + 1e-12:
                raise SpendCapReached(f"TOTAL spend ceiling ${self.total_cap_usd:.4f} reached (all runs so far ${self.total_usd():.4f}, in flight "
                                      f"${self._reserved:.4f}, next call worst case ${worst_case_usd:.4f}); stopping")
            self._reserved += worst_case_usd

    def release(self, worst_case_usd: float) -> None:
        if worst_case_usd <= 0:
            return
        with self._lock:
            self._reserved = max(0.0, self._reserved - worst_case_usd)

    def add(self, actual_usd: float) -> None:
        if actual_usd <= 0:
            return
        with self._lock, self._flock():
            self.spent_usd += actual_usd
            if self.ledger_path is not None:
                try:
                    base = self.total_usd()
                except SpendCapReached:  # unreadable ledger: the cost of this finished call must not be lost, and nothing more may be spent
                    base = self.total_cap_usd if self.total_cap_usd is not None else self.spent_usd - actual_usd
                tmp = self.ledger_path.with_suffix(".tmp")
                tmp.write_text(json.dumps({"total_usd": round(base + actual_usd, 8), "updated": time.strftime("%Y-%m-%dT%H:%M:%S")}), encoding="utf-8")
                tmp.replace(self.ledger_path)


def spend_tracker_from_env(env: Mapping[str, str] | None = None) -> SpendTracker:
    """HVP_MAX_SPEND_USD = ceiling for this process; HVP_TOTAL_SPEND_USD = ceiling for ALL runs together, counted in the ledger file
    HVP_SPEND_LEDGER (default ~/.hvp/paid_spend.json)."""
    e = env if env is not None else os.environ
    total = _ceiling_from(e.get("HVP_TOTAL_SPEND_USD"), "HVP_TOTAL_SPEND_USD")
    ledger = e.get("HVP_SPEND_LEDGER") or (str(Path.home() / ".hvp" / "paid_spend.json") if total is not None else None)
    return SpendTracker(spend_cap_usd(e), total_cap_usd=total, ledger_path=ledger)


LENGTH_RETRY_CAP = 48000  # CR-039: a reply emptied by the token limit is retried once with a doubled budget, never above this


def _bad_reply_detail(raw: bytes | str) -> str:
    """Why a reply was unreadable, WITHOUT its content (CR-036): finish reason, content type and token counts. A reasoning model that spends its
    whole max_tokens on thinking answers with content null and finish_reason=length, and is still billed."""
    try:
        obj = json.loads(raw)
        ch = (obj.get("choices") or [{}])[0]
        usage = obj.get("usage") or {}
        reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
        content = (ch.get("message") or {}).get("content")
        err = obj.get("error")
        parts = [f"finish_reason={ch.get('finish_reason')}", f"content={type(content).__name__}", f"completion_tokens={usage.get('completion_tokens')}",
                 f"reasoning_tokens={reasoning}"]
        if isinstance(err, dict):
            parts.append(f"error_code={err.get('code')}")
        return " ".join(parts)
    except Exception:  # noqa: BLE001 - a diagnostic must never break the call
        return "unparseable body"


def _reasoning_tokens(obj: Mapping[str, Any]) -> int | None:
    """CR-049: the reasoning tokens a reply reports (`usage.completion_tokens_details.reasoning_tokens`), or None unless it is an honest non-negative integer.
    A figure that is missing or malformed is left out, never invented."""
    details = (obj.get("usage") or {}).get("completion_tokens_details")
    n = details.get("reasoning_tokens") if isinstance(details, dict) else None
    return n if isinstance(n, int) and not isinstance(n, bool) and n >= 0 else None


EXHAUSTED_SHARE = 0.9  # CR-051: a call that ended with `length` after spending at least this share of its token budget on reasoning "exhausted its thinking"


def _reply_facts(obj: Any) -> dict[str, Any]:
    """CR-051: how a reply says it ended: the finish reason and the reasoning tokens, each only when reported as such (a malformed reply gives {})."""
    if not isinstance(obj, dict):
        return {}
    facts: dict[str, Any] = {}
    choices = obj.get("choices")
    first = choices[0] if isinstance(choices, list) and choices else None
    finish = first.get("finish_reason") if isinstance(first, dict) else None
    if isinstance(finish, str):
        facts["finish"] = finish
    if (reasoning := _reasoning_tokens(obj)) is not None:
        facts["reasoning"] = reasoning
    return facts


def thinking_exhausted(note: Mapping[str, Any]) -> bool:
    """CR-051: the call ended at the token limit AND at least EXHAUSTED_SHARE of the budget it was sent with went to reasoning, so what came back is empty or cut.
    A call that did not report its reasoning tokens (or the budget) cannot be classified and is not counted; a long visible answer that was cut is not this."""
    reasoning, budget = note.get("reasoning"), note.get("max_tokens")
    return bool(note.get("finish") == "length" and isinstance(reasoning, int) and not isinstance(reasoning, bool) and isinstance(budget, int)
                and not isinstance(budget, bool) and budget > 0 and reasoning >= EXHAUSTED_SHARE * budget)


def worst_case_usd(model: Mapping[str, Any], prompt: str, max_tokens: int) -> float:
    """Upper bound of one call on a priced endpoint (0.0 when the endpoint has no `price`, i.e. it is free)."""
    pr = model.get("price")
    if not pr:
        return 0.0
    return (len(prompt) / 3 * float(pr["in_per_mtok"]) + max_tokens * float(pr["out_per_mtok"])) / 1e6


def call_cost_usd(model: Mapping[str, Any], usage: Mapping[str, Any], reported: Any = None) -> float:
    """Actual cost: the provider-reported figure when it is a non-negative number, else tokens x the registry `price`, else 0."""
    if isinstance(reported, (int, float)) and not isinstance(reported, bool) and reported >= 0:
        return float(reported)
    pr = model.get("price")
    if not pr:
        return 0.0
    return (int(usage.get("in", 0)) * float(pr["in_per_mtok"]) + int(usage.get("out", 0)) * float(pr["out_per_mtok"])) / 1e6


PROTECTED_BODY_KEYS = ("model", "messages", "stream")  # request_options can add or tune fields but never replace these


def _error_note(raw: bytes | str, limit: int = 110) -> str:
    """CR-042: the provider's reason for an HTTP error on one line, key-like strings masked. It is the provider's message, never our prompt."""
    try:
        obj = json.loads(raw)
        err = obj.get("error", obj) if isinstance(obj, dict) else obj
        text = err.get("message") if isinstance(err, dict) else err
        text = str(text) if text else (raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw))
    except (ValueError, TypeError, AttributeError):
        text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
    return redact_text(" ".join(text.split()))[:limit]


class ChatClient:
    def __init__(self, ame: AME, env: Mapping[str, str] | None = None, http: HttpPost = urllib_post, timeout_s: float = 90.0,
                 max_tokens: int = 4096, temperature: float = 0.2, attempts: int = 5, spend: SpendTracker | None = None) -> None:
        self.ame, self.env, self.http = ame, env if env is not None else os.environ, http
        self._tl = threading.local()  # start time of the attempt in flight, per thread (HVP_TRACE)
        self.spend = spend if spend is not None else spend_tracker_from_env(self.env)
        self.timeout_s, self.max_tokens, self.temperature, self.attempts = timeout_s, max_tokens, temperature, attempts
        self.calls: list[dict[str, Any]] = []  # redacted audit trail (no prompts, no keys)
        self._lock = threading.Lock()  # the AME is single-threaded; HTTP I/O happens OUTSIDE this lock
        self._tl = threading.local()  # per-thread: lease token of the last successful completion (see last_lease)
        # CR-051: the pilot builds ONE client per arm, so what this client has paid is the arm's spend. `arm_cap_usd` (the arm's `max_spend_usd`, set by the pilot) is
        # looked at only before the one enlarged retry of CR-039, the single place where a call is made bigger than the caller asked for.
        self.arm_cap_usd: float | None = None
        self._arm_spent = 0.0
        self._arm_lock = threading.Lock()

    def arm_spent_usd(self) -> float:
        with self._arm_lock:
            return self._arm_spent

    def _pay(self, usd: float) -> None:
        """A real cost goes to the process-wide ledger and to this client's own meter. (Completed calls only: under --workers > 1 the calls other rows have in
        flight are not counted by the cap check on the enlarged retry.)"""
        self.spend.add(usd)
        with self._arm_lock:
            self._arm_spent += usd

    def _note(self, entry: dict[str, Any]) -> None:
        """Record one attempt in the audit trail; with HVP_TRACE=1 also print one progress line (provider/model, outcome, seconds, cost)."""
        self.calls.append(entry)
        if os.environ.get("HVP_TRACE"):
            secs = entry.get("ms", 0) / 1000 if "ms" in entry else time.monotonic() - getattr(self._tl, "t", time.monotonic())
            sys.stderr.write(f"[trace {time.strftime('%H:%M:%S')}] {entry.get('provider')}/{entry.get('model')} {entry.get('outcome')} {secs:.0f}s "
                             f"cost={entry.get('cost_usd', '-')} {str(entry.get('detail', ''))[:90]}\n")
            sys.stderr.flush()

    def _ame(self, method: str, *a: Any, **k: Any) -> Any:
        with self._lock:
            return getattr(self.ame, method)(*a, **k)

    def _key(self, provider_id: str) -> str:
        ref = next(p["key_ref"] for p in self._providers() if p["id"] == provider_id)
        if ref.startswith("none:"):
            return ""  # keyless endpoint
        if not ref.startswith("env:"):
            raise ProviderUnavailable(f"{provider_id}: only env: / none: key references are supported in the in-process client")
        key = self.env.get(ref[4:], "")
        if not key:
            raise ProviderUnavailable(f"{provider_id}: environment variable {ref[4:]} is not set")
        return key

    def _providers(self) -> list[dict[str, Any]]:
        seen: dict[str, dict[str, Any]] = {}
        for ep in self.ame.eps.values():
            seen[ep.provider["id"]] = ep.provider
        return list(seen.values())

    def last_lease(self) -> str | None:
        """Lease token of the most recent successful completion ON THIS THREAD. The pipeline attaches it to the candidate that
        completion produced so the verdict can be reported back (spec 05: downstream_result -> EWMA + probation)."""
        token: str | None = getattr(self._tl, "token", None)
        return token

    def feedback(self, token: str, downstream: str) -> None:
        """downstream: accepted | rejected_by_gate | rejected_by_vote (see AME.feedback)."""
        self._ame("feedback", token, downstream)

    def _priced_endpoints(self) -> tuple[str, ...]:
        return tuple(f"{ep.provider['id']}/{ep.model['id']}" for ep in self.ame.eps.values() if ep.model.get("price"))

    def complete(self, prompt: str, family: str | None, run_id: str, capability: str = "codegen_api", priority: str = "P2",
                 sensitivity: str = "public") -> str:
        last = "no endpoint available"
        tried: set[str] = set()
        known = {ep.model["family"] for ep in self.ame.eps.values()}
        pref = family if family in known else None  # a family label that is not in the registry (e.g. "arbiter") means "any"
        attempts = self.attempts
        failed: list[str] = []  # endpoints that already failed during THIS call: rotate instead of hammering one
        bump: dict[str, int] = {}  # CR-039: endpoint -> the doubled max_tokens of its one-time retry
        net_retried: set[str] = set()  # CR-041: priced endpoints that already got their one extra attempt after a network error
        priced = self._priced_endpoints()
        priced_fams = {ep.model["family"] for ep in self.ame.eps.values() if ep.model.get("price")}
        while attempts > 0:
            # a priced endpoint is only ever used when its family is asked for by name (the ladder's last rung), never as "any family"
            excl = tuple(failed) + (priced if pref is None else ())
            sel = self._ame("request", run_id, capability, 1, sensitivity=sensitivity, priority=priority, only_family=pref,
                                   exclude_endpoints=excl)
            if not sel.leases:
                if not failed:  # keep a specific earlier failure (e.g. "key not set") rather than the generic shortfall
                    last = sel.shortfall or last
                if pref is not None and pref not in priced_fams:  # availability beats diversity: fall back to any FREE family (priced endpoints are
                    pref = None  # excluded above). A PRICED family is never answered by another family: that would label a free model's reply "paid" (CR-027)
                    continue
                break
            attempts -= 1
            lease = sel.leases[0]
            if lease.token in tried:
                break
            tried.add(lease.token)
            failed.append(f"{lease.provider_id}/{lease.model_id}")  # removed again only on success (we return)
            try:
                ep = self._ame("authorize", lease.token, run_id)
                key = self._key(lease.provider_id)
            except (LeaseError, ProviderUnavailable) as e:
                last = redact_text(str(e))
                continue
            url = ep.provider["base_url"].rstrip("/") + "/chat/completions"
            payload: dict[str, Any] = {"model": lease.model_id, "messages": [{"role": "user", "content": prompt}],
                                       "temperature": self.temperature, "max_tokens": self.max_tokens}
            payload.update({k: v for k, v in (ep.model.get("request_options") or {}).items() if k not in PROTECTED_BODY_KEYS})
            payload = {k: v for k, v in payload.items() if v is not None}  # CR-052: `null` in request_options REMOVES a default field (e.g. "temperature")
            if f"{lease.provider_id}/{lease.model_id}" in bump:
                payload["max_tokens"] = bump[f"{lease.provider_id}/{lease.model_id}"]
            body = json.dumps(payload).encode()
            sent_max = int(payload.get("max_tokens") or self.max_tokens)
            worst = worst_case_usd(ep.model, prompt, sent_max)
            self.spend.reserve(worst)  # raises SpendCapReached (not caught below): nothing is sent past the ceiling
            headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})}
            rec = {"provider": lease.provider_id, "model": lease.model_id, "family": lease.family, "run_id": run_id}
            t_call = time.monotonic()
            self._tl.t = t_call
            try:
                status, hdrs, raw = self.http(url, headers, body, self.timeout_s)
            except (TimeoutError, OSError, http.client.HTTPException) as e:  # IncompleteRead & co. are HTTPException, not OSError
                self._ame("report", lease.token, "timeout")
                self._note({**rec, "outcome": "network_error", "detail": redact_text(type(e).__name__)})
                last = f"{lease.provider_id}: network error ({type(e).__name__})"
                ek = f"{lease.provider_id}/{lease.model_id}"
                if ep.model.get("price") and ek not in net_retried:
                    # CR-041: a PRICED family has one endpoint; giving up on it for good after one timeout loses the candidate. OpenRouter routes
                    # every request afresh, so one more attempt often lands on a faster provider (bounded by the total deadline of CR-040).
                    net_retried.add(ek)
                    failed.remove(ek)
                continue
            finally:
                self.spend.release(worst)  # the real cost (if any) is added once the reply is parsed
            reported_cost: Any = None
            if status == 200:
                try:
                    reported_cost = (json.loads(raw).get("usage") or {}).get("cost")
                except (ValueError, AttributeError):
                    reported_cost = None
            if status == 429:
                ra = {k.lower(): v for k, v in hdrs.items()}.get("retry-after")
                try:
                    wait = float(ra) if ra is not None else None
                except ValueError:
                    wait = None
                self._ame("report", lease.token, "rate_limited", retry_after_s=wait)
                self._note({**rec, "outcome": "rate_limited", "retry_after": wait})
                last = f"{lease.provider_id}: rate limited"
                continue
            if status >= 500 or status in (401, 403, 404):
                self._ame("report", lease.token, "error")
                why = _error_note(raw)  # CR-042: the provider's own reason (a 404 from OpenRouter says which routing condition nothing satisfied)
                self._note({**rec, "outcome": f"http_{status}", **({"detail": why} if why else {})})
                last = f"{lease.provider_id}: HTTP {status}" + (f": {why}" if why else "")
                continue
            usage: dict[str, Any] = {}
            facts: dict[str, Any] = {}
            try:
                obj = json.loads(raw)
                text = obj["choices"][0]["message"]["content"]
                if not isinstance(text, str) or (not text.strip() and obj["choices"][0].get("finish_reason") == "length"):
                    raise TypeError("content is not text, or empty because the token limit was reached")  # CR-039: an emptied reply is not an answer
                u = obj.get("usage") or {}
                usage = {"in": int(u.get("prompt_tokens", 0) or 0), "out": int(u.get("completion_tokens", 0) or 0)}
                if (reasoning := _reasoning_tokens(obj)) is not None:
                    usage["reasoning"] = reasoning  # CR-049: part of `out`, kept apart so the report can show how much of it was thinking
                facts = _reply_facts(obj)
            except (KeyError, IndexError, TypeError, json.JSONDecodeError):
                lost_cost = call_cost_usd(ep.model, {}, reported_cost)
                self._pay(lost_cost)  # the provider may have billed a reply we could not read
                detail = _bad_reply_detail(raw)
                ek = f"{lease.provider_id}/{lease.model_id}"
                cur = sent_max
                truncated = "finish_reason=length" in detail
                # A reply emptied by the token limit is the MODEL's budget problem, not the endpoint's health: it must not trip the breaker, and it
                # gets one retry on the same endpoint with a doubled budget (CR-039). Any other unreadable reply is an endpoint failure as before.
                self._ame("report", lease.token, "ok" if truncated else "error")
                retry, bigger = None, cur
                if truncated and ek not in bump and cur < LENGTH_RETRY_CAP:
                    bigger = min(cur * 2, LENGTH_RETRY_CAP)
                    # CR-051: not when the worst case of the enlarged call could take the arm past its own cap (the first attempt is already in the meter)
                    over = self.arm_cap_usd is not None and self.arm_spent_usd() + worst_case_usd(ep.model, prompt, bigger) > self.arm_cap_usd
                    retry = "blocked_arm_cap" if over else "enlarged"
                try:
                    bad_facts = _reply_facts(json.loads(raw))
                except ValueError:
                    bad_facts = {}
                self._note({**rec, "outcome": "bad_response", "detail": detail, **bad_facts, "max_tokens": cur, **({"retry": retry} if retry else {}),
                            **({"cost_usd": round(lost_cost, 8)} if lost_cost else {})})
                if retry == "enlarged":
                    bump[ek] = bigger
                    failed.remove(ek)  # the same endpoint is asked again, with the bigger budget
                last = (f"{lease.provider_id}: reply cut by the token limit; the enlarged retry was NOT made because it could take the arm past its spend cap "
                        f"(${self.arm_cap_usd or 0.0:.4f})" if retry == "blocked_arm_cap" else f"{lease.provider_id}: malformed response")
                continue
            self._ame("report", lease.token, "ok")
            if not usage.get("in") and not usage.get("out"):  # provider did not report usage: estimate (~4 chars per token), flagged as estimated
                usage = {"in": len(prompt) // 4, "out": len(text) // 4, "estimated": True}
            cost = call_cost_usd(ep.model, usage, reported_cost)
            self._pay(cost)
            self._note({**rec, "outcome": "ok", "chars": len(text), "usage": usage, **facts, "max_tokens": sent_max, "ms": round(1000 * (time.monotonic() - t_call)),
                               **({"cost_usd": round(cost, 8)} if worst or cost else {})})
            self._tl.token = lease.token
            return text
        raise ProviderUnavailable(redact_text(last))
