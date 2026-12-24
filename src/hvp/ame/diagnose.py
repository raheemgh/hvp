"""`hvp diagnose`: WHY does a provider fail, and which models does it really serve right now?

`hvp probe` answers "does this model write correct code"; when it reports 0 it cannot say why. This module asks the provider itself:
  1. is there a key (never printed)?  2. can we connect (DNS / TLS / reset / timeout)?  3. what does `GET <base>/models` return
  (401 key, 403 region or permission, 404 path)?  4. which of the registry's model ids are really listed (the bundled catalog is a
  snapshot: ids rotate, and a stale id is a typical reason for "0 models")?  5. does one tiny chat call work?
With ``--write`` it also produces a registry whose models come from the LIVE lists (known models keep their limits, new ones start
as `probation`), ready for `hvp probe`."""
from __future__ import annotations

import copy
import json
import re
import socket
import ssl
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from hvp.core.redact import redact_text

from .catalog import family_of
from .keys import KeyResolver, KeyUnavailable

# (method, url, headers, body, timeout_s) -> (http status, response text). Network failures are RAISED (OSError family).
HttpFn = Callable[[str, str, dict[str, str], bytes | None, float], tuple[int, str]]

_NOT_CHAT = re.compile(r"embed|whisper|tts|speech|audio|moderat|guard|rerank|ocr|dall|flux|stable-?diffusion|sdxl|transcri|safety|imagen|veo|lyria", re.I)
_REGION_WORDS = re.compile(r"country|region|territor|not supported|sanction|unsupported location|not available in your", re.I)
_WAF = re.compile(r"cloudflare|error code:\s*10\d\d|access denied|attention required", re.I)
CHAT_PROMPT = "Reply with the single word: ok"


def make_http(proxy: str | None = None) -> HttpFn:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy, "https": proxy} if proxy else {}))

    def http(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float) -> tuple[int, str]:
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with opener.open(req, timeout=timeout) as r:  # noqa: S310 - the URL comes from the owner's registry
                return r.status, r.read(1_000_000).decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read(50_000).decode("utf-8", "replace")

    return http


def classify_network_error(e: BaseException) -> tuple[str, str]:
    reason = e.reason if isinstance(e, urllib.error.URLError) else e
    if isinstance(reason, socket.gaierror):
        return "dns", "the host name cannot be resolved (DNS or a network filter)"
    if isinstance(reason, ssl.SSLError):
        return "tls", "TLS handshake failed (a middlebox, a wrong clock, or a block)"
    if isinstance(reason, ConnectionResetError):
        return "reset", "connection reset: typical of a region/IP block or a filtering firewall"
    if isinstance(reason, ConnectionRefusedError):
        return "refused", "connection refused (wrong host/port, or blocked)"
    if isinstance(reason, TimeoutError | socket.timeout):
        return "timeout", "no answer in time: the network blocks it, or the provider is overloaded"
    return "network", f"network error ({type(reason).__name__})"


def _message(body: str) -> str:
    try:
        obj = json.loads(body)
        err = obj.get("error", obj) if isinstance(obj, dict) else obj
        msg = err.get("message") if isinstance(err, dict) else err
        text = str(msg if msg else body)
    except (ValueError, AttributeError):
        text = body
    return redact_text(" ".join(text.split()))[:160]


def classify_http(status: int, body: str) -> tuple[str, str]:
    if status == 200:
        return "ok", ""
    msg = _message(body)
    if status in (401, 403, 404) and _WAF.search(body):
        return "waf", f"blocked by the provider's firewall (Cloudflare-style page) for this IP: a VPN exit can be flagged; try another exit server/country: {msg}"
    if status == 401:
        return "key", f"the key was rejected (wrong key for this provider, or expired): {msg}"
    if status == 402:
        return "credit", f"no credits: {msg}"
    if status == 403:
        if _REGION_WORDS.search(body):
            return "region", f"access refused for your country/region: {msg}"
        return "forbidden", f"refused: the key lacks permission, OR your region/IP is blocked: {msg}"
    if status == 404:
        return "path", f"not found: wrong base_url/model id, or the provider hides the endpoint from blocked IPs: {msg}"
    if status == 429:
        return "quota", f"rate limited / daily quota used: {msg}"
    if status >= 500:
        return "server", f"provider error {status}: {msg}"
    return "http", f"HTTP {status}: {msg}"


def _norm(model_id: str) -> str:
    return model_id.removeprefix("models/")  # Gemini lists `models/gemini-...` but chats with `gemini-...`


def parse_models(body: str) -> list[dict[str, Any]]:
    try:
        obj = json.loads(body)
    except ValueError:
        return []
    items = obj.get("data") if isinstance(obj, dict) and isinstance(obj.get("data"), list) else obj.get("models") if isinstance(obj, dict) else obj
    out: list[dict[str, Any]] = []
    for it in items if isinstance(items, list) else []:
        if isinstance(it, str):
            out.append({"id": _norm(it)})
        elif isinstance(it, dict) and (it.get("id") or it.get("name")):
            out.append({**it, "id": _norm(str(it.get("id") or it.get("name")))})
    return out


def _is_free_openrouter(m: Mapping[str, Any]) -> bool:
    pr = m.get("pricing") or {}
    return str(m["id"]).endswith(":free") or (bool(pr) and str(pr.get("prompt")) in ("0", "0.0") and str(pr.get("completion")) in ("0", "0.0"))


def _size_b(model_id: str) -> float:
    found = re.findall(r"(\d+(?:\.\d+)?)\s*b(?![a-z])", model_id.lower())
    return max((float(x) for x in found), default=0.0)


@dataclass
class ProviderReport:
    provider: str
    verdict: str = "?"            # OK | USABLE | NO_KEY | KEY | BLOCKED | NETWORK | PATH | QUOTA | ERROR
    detail: str = ""
    listed: int = 0
    registry_models: list[tuple[str, bool | None]] = field(default_factory=list)  # (id, listed live? None = unknown)
    candidates: list[str] = field(default_factory=list)  # live chat-capable ids the registry does not know yet
    chat: str = ""
    live: list[dict[str, Any]] = field(default_factory=list)


def check_provider(p: Mapping[str, Any], env: Mapping[str, str], http: HttpFn, timeout_s: float = 20.0, chat: bool = True) -> ProviderReport:
    rep = ProviderReport(p["id"])
    try:
        key = KeyResolver(env).get(p["key_ref"])
    except KeyUnavailable:
        name = p["key_ref"].split(":", 1)[-1]
        rep.verdict, rep.detail = "NO_KEY", f"no key found for {p['key_ref']}: put {name}=... in .env"
        return rep
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})}
    base = p["base_url"].rstrip("/")
    t0 = time.monotonic()
    try:
        status, body = http("GET", base + "/models", headers, None, timeout_s)
    except (OSError, urllib.error.URLError) as e:
        kind, hint = classify_network_error(e)
        rep.verdict = "NETWORK" if kind in ("dns", "tls", "refused", "timeout", "network") else "BLOCKED"
        rep.detail = f"{kind}: {hint}"
        return rep
    kind, hint = classify_http(status, body)
    listed_ok = kind == "ok"
    if listed_ok:
        rep.live = parse_models(body)
        rep.listed = len(rep.live)
        live_ids = {m["id"] for m in rep.live}
        rep.registry_models = [(m["id"], _norm(m["id"]) in live_ids) for m in p["models"]]
        known = {_norm(m["id"]) for m in p["models"]}
        cand = [m for m in rep.live if m["id"] not in known and not _NOT_CHAT.search(m["id"])]
        if p["id"] == "openrouter" or "openrouter.ai" in base:
            cand = [m for m in cand if _is_free_openrouter(m)]
        rep.candidates = [m["id"] for m in sorted(cand, key=lambda m: (-_size_b(m["id"]), m["id"]))]
    else:
        rep.registry_models = [(m["id"], None) for m in p["models"]]
        rep.detail = f"GET /models: {kind}: {hint}" if kind != "path" else f"GET /models: not available ({status}); trying chat directly"
    if chat and p["models"]:
        first = next((m["id"] for m, (_i, ok) in zip(p["models"], rep.registry_models, strict=True) if ok), p["models"][0]["id"])
        body_chat = json.dumps({"model": first, "messages": [{"role": "user", "content": CHAT_PROMPT}], "max_tokens": 16, "temperature": 0}).encode()
        try:
            t1 = time.monotonic()
            cs, cb = http("POST", base + "/chat/completions", headers, body_chat, timeout_s)
            ck, ch = classify_http(cs, cb)
            rep.chat = f"{first}: OK in {1000 * (time.monotonic() - t1):.0f} ms" if ck == "ok" else f"{first}: {ck}: {ch}"
            chat_ok = ck == "ok"
        except (OSError, urllib.error.URLError) as e:
            ck, ch = classify_network_error(e)
            rep.chat, chat_ok = f"{first}: {ck}: {ch}", False
    else:
        chat_ok, ck = False, "skipped"
    if listed_ok and chat_ok:
        missing = [i for i, ok in rep.registry_models if ok is False]
        rep.verdict = "OK" if not missing else "USABLE"
        rep.detail = f"{rep.listed} models listed in {1000 * (time.monotonic() - t0):.0f} ms" + (f"; {len(missing)} registry id(s) NOT listed (stale?)" if missing else "")
    elif chat_ok:  # chat works although /models does not (some providers hide it)
        rep.verdict, rep.detail = "USABLE", rep.detail or "chat works; /models not available"
    else:
        worst = classify_http(status, body)[0] if not listed_ok else ck
        rep.verdict = {"key": "KEY", "region": "BLOCKED", "forbidden": "BLOCKED", "waf": "BLOCKED", "quota": "QUOTA", "path": "PATH", "credit": "QUOTA"}.get(worst, "ERROR")
        rep.detail = rep.detail or rep.chat
    return rep


def refresh_registry(registry: dict[str, Any], reports: list[ProviderReport], max_models: int = 6, drop_failed: bool = False) -> tuple[dict[str, Any], list[str]]:
    """The registry with each reachable provider's models taken from its LIVE list; unreachable providers are kept (or dropped)."""
    out = copy.deepcopy(registry)
    by_id = {r.provider: r for r in reports}
    notes: list[str] = []
    keep: list[dict[str, Any]] = []
    for p in out["providers"]:
        r = by_id.get(p["id"])
        if r is None:
            keep.append(p)
            continue
        if r.verdict not in ("OK", "USABLE") or not r.live:
            if drop_failed and r.verdict not in ("OK", "USABLE"):
                notes.append(f"{p['id']}: dropped ({r.verdict})")
                continue
            notes.append(f"{p['id']}: kept as is ({r.verdict}: no live list to refresh from)")
            keep.append(p)
            continue
        live_ids = {m["id"] for m in r.live}
        known = [m for m in p["models"] if _norm(m["id"]) in live_ids]
        rpm_default = min((int(m["limits"]["rpm"]) for m in p["models"]), default=5)
        extras = []
        for cid in r.candidates[: max(0, max_models - len(known))]:
            extras.append({"id": cid, "family": family_of(cid), "context_tokens": 8192, "capabilities": ["codegen_api", "repair"],
                           "limits": {"rpm": rpm_default, "rpd": None, "tpm": None, "tpd": None}, "reset": "utc_midnight",
                           "status": "probation", "canary": {"pass_rate": None, "last_run_at": None}})
        p["models"] = known[:max_models] + extras
        notes.append(f"{p['id']}: {len(known)} known model(s) still listed, {len(extras)} new from the live list"
                     f"{'' if p['models'] else ' (NONE usable)'}")
        if p["models"]:
            keep.append(p)
    out["providers"] = keep
    return out, notes


def run(registry: dict[str, Any], env: Mapping[str, str], http: HttpFn, only: list[str] | None = None, timeout_s: float = 20.0,
        chat: bool = True) -> list[ProviderReport]:
    return [check_provider(p, env, http, timeout_s, chat) for p in registry["providers"] if not only or p["id"] in only]


def render(reports: list[ProviderReport], registry: Mapping[str, Any]) -> str:
    lines: list[str] = []
    fam = {p["id"]: {m["family"] for m in p["models"]} for p in registry["providers"]}
    for r in reports:
        lines.append(f"[{r.verdict:8s}] {r.provider}: {r.detail}")
        if r.chat:
            lines.append(f"            chat check: {r.chat}")
        stale = [i for i, ok in r.registry_models if ok is False]
        if stale:
            lines.append(f"            NOT listed by the provider (stale ids): {', '.join(stale[:6])}")
        if r.candidates:
            lines.append(f"            live models not in your registry: {', '.join(r.candidates[:6])}")
    ok = [r for r in reports if r.verdict in ("OK", "USABLE")]
    families = sorted({f for r in ok for f in fam.get(r.provider, set())})
    lines.append(f"\nreachable providers: {len(ok)} of {len(reports)}; families they serve (from the registry): {', '.join(families) or 'none'}")
    if len(families) < 3:
        lines.append("WARNING: the voting needs at least 3 different families. Add providers (keyless: kilo, ovh, llm7; or cloudflare) and run diagnose again.")
    return "\n".join(lines)
