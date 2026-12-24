"""Runs INSIDE the sandbox (python). Reads _job.json, evaluates candidate.py on inputs, writes _result.json.

Job: {"fn": str, "inputs": [{"args": [...], "kwargs": {...}}], "case_timeout_s": float}
Result: {"load_error": str|None, "outs": [{"ok": v} | {"exc": name}], "net_attempts": int, "violations": [str]}
Spec: 03 section 6 (gates run on workers), 06 rules 2-3 (network attempts are counted and fail the job).
"""
import builtins
import importlib.util
import json
import math
import os
import signal
import socket
import sys
from typing import Any

WS = os.path.realpath(os.getcwd())
NET = [0]
VIOL: list[str] = []


def _deny_net(*a, **k):
    NET[0] += 1
    raise PermissionError("network disabled in sandbox")


for _n in ("connect", "connect_ex", "sendto", "bind", "listen"):
    setattr(socket.socket, _n, _deny_net)
socket.create_connection = _deny_net
socket.getaddrinfo = _deny_net

_REAL_OPEN = builtins.open
_ALLOWED_RO = tuple(os.path.realpath(p) for p in {sys.prefix, sys.base_prefix, sys.exec_prefix, "/usr/lib", "/usr/local/lib", "/etc/localtime", "/usr/share/zoneinfo"})


def _guard_open(file, mode="r", *a, **k):
    if isinstance(file, (str, bytes, os.PathLike)):
        p = os.path.realpath(os.fsdecode(file))
        inside = p == WS or p.startswith(WS + os.sep)
        ro_ok = ("w" not in mode and "a" not in mode and "+" not in mode and "x" not in mode) and p.startswith(_ALLOWED_RO)
        if not (inside or ro_ok):
            VIOL.append("open:" + p[:160])
            raise PermissionError("path outside workspace")
    return _REAL_OPEN(file, mode, *a, **k)


class _Timeout(BaseException):
    pass


def _alarm(signum, frame):
    raise _Timeout()


def norm(x, depth=0):
    if depth > 20:
        return {"__repr__": "too_deep"}
    if x is None or isinstance(x, (bool, int, str)):
        return x
    if isinstance(x, float):
        if math.isnan(x):
            return {"__float__": "nan"}
        if math.isinf(x):
            return {"__float__": "inf" if x > 0 else "-inf"}
        return x
    if isinstance(x, (list, tuple)):
        return [norm(i, depth + 1) for i in x]
    if isinstance(x, (set, frozenset)):
        return {"__set__": sorted(json.dumps(norm(i, depth + 1), sort_keys=True) for i in x)}
    if isinstance(x, dict):
        return {str(k): norm(v, depth + 1) for k, v in x.items()}
    if isinstance(x, bytes):
        return {"__bytes__": x.hex()}
    return {"__repr__": type(x).__name__}


def main():
    job = json.load(_REAL_OPEN("_job.json", encoding="utf-8"))
    res: dict[str, Any] = {"load_error": None, "outs": [], "net_attempts": 0, "violations": []}
    builtins.open = _guard_open
    fn = None
    try:
        spec = importlib.util.spec_from_file_location("candidate", os.path.join(WS, "candidate.py"))
        if spec is None or spec.loader is None:
            raise ImportError("no loader")
        mod = importlib.util.module_from_spec(spec)
        sys.modules["candidate"] = mod
        spec.loader.exec_module(mod)
        fn = getattr(mod, job["fn"], None)
        if not callable(fn):
            res["load_error"] = "missing_function"
    except BaseException as e:  # noqa: BLE001 - candidate code is untrusted
        res["load_error"] = type(e).__name__
    signal.signal(signal.SIGALRM, _alarm)
    for inp in job["inputs"]:
        if fn is None:
            res["outs"].append({"exc": "LoadError"})
            continue
        signal.setitimer(signal.ITIMER_REAL, float(job.get("case_timeout_s", 2.0)))
        try:
            v = fn(*inp.get("args", []), **inp.get("kwargs", {}))
            signal.setitimer(signal.ITIMER_REAL, 0)
            res["outs"].append({"ok": norm(v)})
        except _Timeout:
            res["outs"].append({"exc": "Timeout"})
        except BaseException as e:  # noqa: BLE001
            signal.setitimer(signal.ITIMER_REAL, 0)
            res["outs"].append({"exc": type(e).__name__})
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
    res["net_attempts"] = NET[0]
    res["violations"] = VIOL[:20]
    builtins.open = _REAL_OPEN
    with _REAL_OPEN("_result.json", "w", encoding="utf-8") as fh:
        json.dump(res, fh)


main()
