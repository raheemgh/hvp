"""Log/object redaction of keys and tokens (spec 06 rules 6-7)."""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

REDACTED = "[REDACTED]"
_PLAIN = [
    re.compile(r"sk-[A-Za-z0-9_\-]{12,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-~+/]{8,}=*"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9\-]{10,}"),
]
_KV = re.compile(r"(?i)(api[-_]?key|x-api-key|authorization|token|secret|password)(\"?\s*[:=]\s*\"?)([^\s\",;]{4,})")
# Source code (`code=True`): a key=value pair is only a secret when the value is a quoted LITERAL. `token = parts[0]` or
# `password = hash_pw(x)` are expressions, not secrets (a parser's loop variable must not make a candidate fail the scan).
_KV_CODE = re.compile(r"""(?i)(api[-_]?key|x-api-key|authorization|token|secret|password)(["']?\s*[:=]\s*)(["'`])([^"'`\n]{8,}?)\3""")
_TOKEN = re.compile(r"[A-Za-z0-9_\-+/=]{32,}")
_HEX = re.compile(r"[0-9a-f]{32,128}")
_SENSITIVE_KEY = re.compile(r"(?i)(api[-_]?key|authorization|secret|password|token)")


def shannon_entropy(s: str) -> float:
    if not s:
        return 0.0
    n = len(s)
    return -sum((c / n) * math.log2(c / n) for c in Counter(s).values())


def _is_blob_secret(tok: str) -> bool:
    return not _HEX.fullmatch(tok) and shannon_entropy(tok) > 4.2  # hashes are not secrets


def redact_text(text: str, code: bool = False) -> str:
    """Redact key-like strings. ``code=True`` is for source code: only quoted literals count as key=value secrets."""
    out = text
    for pat in _PLAIN:
        out = pat.sub(REDACTED, out)
    if code:
        out = _KV_CODE.sub(lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}{REDACTED}{m.group(3)}", out)
    else:
        out = _KV.sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", out)
    return _TOKEN.sub(lambda m: REDACTED if _is_blob_secret(m.group(0)) else m.group(0), out)


def redact_obj(obj: Any) -> Any:
    if isinstance(obj, str):
        return redact_text(obj)
    if isinstance(obj, dict):
        return {k: (REDACTED if _SENSITIVE_KEY.search(str(k)) and isinstance(v, str) else redact_obj(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_obj(v) for v in obj]
    return obj


def find_secrets(text: str, code: bool = False) -> list[str]:
    """Key-like strings found in ``text`` (used by the secret-scan gate). ``code=True``: see ``redact_text``."""
    hits: list[str] = []
    for pat in _PLAIN:
        hits += [m.group(0) for m in pat.finditer(text)]
    hits += [m.group(0) for m in (_KV_CODE if code else _KV).finditer(text)]
    hits += [m.group(0) for m in _TOKEN.finditer(text) if _is_blob_secret(m.group(0))]
    return hits
