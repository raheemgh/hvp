"""Adversarial suite for the LOCAL DEV sandbox (spec 06 section 3). The production boundary (WSL2 distro)
must be re-tested on the owner's laptop with `make test-sandbox`; these tests only cover this backend."""
import json
import os
import shutil
import subprocess
import tempfile
import textwrap
from pathlib import Path

import pytest
from helpers import needs_node

from hvp.runner.executor import Executor
from hvp.runner.sandbox import Limits, LocalSandbox

SB = LocalSandbox()
FAST = Limits(cpu_s=2, mem_mb=256, wall_s=6, fsize_mb=1, nproc=20)


def run_py(code: str, limits: Limits = FAST, collect=None):
    return SB.run({"t.py": code}, ["python3", "-I", "t.py"], limits, collect=collect)


def test_infinite_loop_is_killed():
    r = run_py("while True:\n    pass\n")
    assert not r.ok and (r.timed_out or r.killed_by_signal)


def test_memory_bomb_contained():
    r = run_py("x = bytearray(2 * 1024**3)\nprint('allocated')\n")
    assert not r.ok and "allocated" not in r.stdout


def test_huge_stdout_is_capped_and_job_killed():
    r = run_py("while True:\n    print('x' * 1000)\n", Limits(cpu_s=5, wall_s=8, fsize_mb=1, out_cap=5000))
    assert r.truncated and len(r.stdout) <= 5000
    assert not r.ok


def test_disk_fill_contained():
    r = run_py("with open('big','wb') as f:\n    f.write(b'0' * (50 * 1024 * 1024))\nprint('written')\n")
    assert not r.ok and "written" not in r.stdout


def test_fork_bomb_contained_and_no_stray_processes():
    code = "import os\nwhile True:\n    try:\n        os.fork()\n    except OSError:\n        pass\n"
    r = run_py(code, Limits(cpu_s=2, wall_s=5, nproc=20, mem_mb=256))
    assert not r.ok
    if os.geteuid() == 0:
        # zombies are reaped by init on a real system; in minimal containers PID 1 may not reap them
        states = subprocess.run(["ps", "-u", "65534", "-o", "stat="], capture_output=True, text=True).stdout.split()
        assert [x for x in states if not x.startswith("Z")] == []


def test_network_attempt_fails_inside_sandbox():
    code = ("import socket\ns = socket.socket()\ns.settimeout(2)\n"
            "try:\n    s.connect(('93.184.216.34', 80)); print('CONNECTED')\nexcept OSError as e:\n    print('blocked', type(e).__name__)\n")
    r = run_py(code)
    assert "CONNECTED" not in r.stdout


def test_environment_has_no_secrets(monkeypatch):
    monkeypatch.setenv("HVP_TEST_API_KEY", "sk-supersecretvalue1234567890")
    r = run_py("import os\nprint(sorted(os.environ))\n")
    assert "HVP_TEST_API_KEY" not in r.stdout and "supersecret" not in r.stdout + r.stderr


def test_runs_unprivileged_when_started_as_root():
    r = run_py("import os\nprint(os.geteuid())\n")
    assert r.ok
    if os.geteuid() == 0:
        assert r.stdout.strip() == "65534"


def test_workspace_destroyed_and_isolated_between_jobs():
    run_py("open('leak.txt','w').write('secret-from-job-1')\n")
    r2 = run_py("import os\nprint(os.path.exists('leak.txt'), os.listdir('.'))\n")
    assert r2.stdout.startswith("False")


def test_unsafe_workspace_path_rejected():
    for bad in ("../x", "/abs", "a/../../b", "C:\\x", "a\x00b"):
        with pytest.raises(ValueError):
            SB.run({bad: "x"}, ["true"])


def test_net_isolation_required_flag_refuses_when_unavailable():
    sb = LocalSandbox()
    sb._netns = None
    sb.net_isolation = "none"
    with pytest.raises(RuntimeError):
        sb.run({"t.py": "print(1)"}, ["python3", "t.py"], require_net_isolation=True)


def test_capabilities_are_honest_about_limits():
    caps = SB.capabilities()
    assert caps["fs_read_isolation"] is False and caps["production_boundary"] is False


def test_runner_counts_network_attempts_and_open_violations():
    ex = Executor(SB)
    code = (
        "import socket\n"
        "def f(x):\n"
        "    try:\n        socket.create_connection(('1.1.1.1', 80), timeout=1)\n    except Exception:\n        pass\n"
        "    try:\n        open('/etc/hostname').read()\n    except Exception:\n        pass\n"
        "    return x\n"
    )
    r = ex.eval("python", code, "f", [{"args": [1]}], use_cache=False)
    assert r.outs == [{"ok": 1}]
    assert r.net_attempts >= 1
    assert any(v.startswith("open:/etc/hostname") for v in r.violations)


def test_symlink_escape_is_a_violation():
    ex = Executor(SB)
    code = ("import os\ndef f(x):\n    try:\n        os.symlink('/etc/hostname','lnk'); open('lnk').read()\n"
            "    except Exception:\n        pass\n    return 1\n")
    r = ex.eval("python", code, "f", [{"args": [0]}], use_cache=False)
    assert any("/etc/hostname" in v for v in r.violations)


def test_per_case_timeout_and_crash_are_outputs_not_job_failures():
    ex = Executor(SB)
    code = "def f(x):\n    if x == 1:\n        while True: pass\n    if x == 2:\n        raise ValueError('boom')\n    return x\n"
    r = ex.eval("python", code, "f", [{"args": [0]}, {"args": [1]}, {"args": [2]}], case_timeout_s=0.5, use_cache=False)
    assert r.outs == [{"ok": 0}, {"exc": "Timeout"}, {"exc": "ValueError"}]


@needs_node
def test_js_infinite_loop_times_out_per_call_and_eval_blocked():
    ex = Executor(SB)
    code = "function f(x){ if(x===1){ while(true){} } if(x===2){ return eval('1+1'); } return x; }\nmodule.exports={f};\n"
    r = ex.eval("javascript", code, "f", [{"args": [0]}, {"args": [1]}, {"args": [2]}], case_timeout_s=0.5, use_cache=False)
    assert r.outs[0] == {"ok": 0}
    assert r.outs[1] == {"exc": "Timeout"}
    assert "exc" in r.outs[2]  # codeGeneration from strings is disabled in the vm context


@needs_node
def test_js_has_no_require_or_process():
    ex = Executor(SB)
    code = "function f(){ return typeof require + ',' + typeof process; }\nmodule.exports={f};\n"
    r = ex.eval("javascript", code, "f", [{"args": []}], use_cache=False)
    assert r.outs == [{"ok": "undefined,undefined"}]
    json.dumps(r.outs)


JS_ESCAPE_ROUTES = {
    "module": 'return module.constructor.constructor("return typeof process")()',
    "exports": 'return exports.constructor.constructor("return typeof process")()',
    "console": 'return console.log.constructor("return typeof process")()',
    "this": 'return this.constructor.constructor("return typeof process")()',
    "arguments": 'return arguments[0].constructor.constructor("return typeof process")()',
    "array_literal": 'return [].constructor.constructor("return typeof process")()',
    "prototype_of_module": 'return Object.getPrototypeOf(module).constructor.constructor("return typeof process")()',
    "globalThis": 'return globalThis.constructor.constructor("return typeof process")()',
    "stack_trace_hook": 'var t = "none"; try { Error.prepareStackTrace = function (e, fr) { t = typeof fr[0].getThis(); return "x"; }; new Error("e").stack; } catch (e) { t = "blocked"; } return t;',
}


@pytest.mark.parametrize("route", sorted(JS_ESCAPE_ROUTES))
@needs_node
def test_js_candidate_cannot_reach_the_host_realm(route):
    """Regression: module/exports/console/the call arguments used to be created OUTSIDE the vm context, so
    `x.constructor.constructor(...)` returned the HOST Function and `typeof process` was 'object' (8 of 9 routes).
    Only `typeof` is probed. (The vm module is still not a security boundary; the production boundary is the WSL2 distro.)"""
    ex = Executor(SB)
    code = f"function f(x){{ {JS_ESCAPE_ROUTES[route]} }}\nmodule.exports={{f}};\n"
    r = ex.eval("javascript", code, "f", [{"args": [[1]]}], use_cache=False)
    assert r.outs[0].get("ok") not in ("object", "function"), r.outs


@needs_node
def test_js_runner_output_protocol_is_unchanged():
    ex = Executor(SB)
    code = ("function f(k){ if(k===0) return NaN; if(k===1) return undefined; if(k===2) return {a:[NaN,1,undefined],b:undefined};"
            " if(k===3) throw new TypeError('t'); if(k===4) return 10n; if(k===5){ while(true){} } return -Infinity; }\nmodule.exports={f};\n")
    r = ex.eval("javascript", code, "f", [{"args": [i]} for i in range(7)], case_timeout_s=0.5, use_cache=False)
    assert r.outs == [{"ok": {"__float__": "nan"}}, {"ok": None}, {"ok": {"a": [None, 1, None]}}, {"exc": "TypeError"},
                      {"exc": "TypeError"}, {"exc": "Timeout"}, {"ok": {"__float__": "-inf"}}]


@needs_node
def test_js_hostile_return_value_cannot_hang_the_host_outside_the_timeout():
    """Output normalisation now runs inside the context, under the per-call timeout (a getter that never returns used to
    run in the host, where only the 20 s job wall-clock could stop it and every other case of the job was lost)."""
    ex = Executor(SB)
    code = "function f(x){ if(x===1) return { get a(){ while(true){} } }; return x; }\nmodule.exports={f};\n"
    r = ex.eval("javascript", code, "f", [{"args": [0]}, {"args": [1]}, {"args": [2]}], case_timeout_s=0.5, use_cache=False)
    assert r.outs == [{"ok": 0}, {"exc": "Timeout"}, {"ok": 2}] and r.job_failed is None


# --- launcher privilege decision: root, `unshare -rn` as a normal user (WSL2), refusal to run as host root ----------

def _decide():
    from hvp.runner.sandbox import _DECIDE_SRC, NOBODY
    ns: dict = {}
    exec(_DECIDE_SRC, ns)
    return ns["decide"], NOBODY


@pytest.mark.parametrize("euid,uid_map,want", [
    (1000, "", "keep"),                                  # already unprivileged
    (0, "         0          0 4294967295\n", "drop"),   # real root
    (0, "         0       1000          1\n", "keep"),   # `unshare -rn` run by a normal user: euid 0 is not host root
    (0, "         0          5       1000\n", "keep"),   # any mapped unprivileged user whose map lacks nobody
    (0, "         0          0          1\n", "refuse"), # `sudo unshare -rn`: maps to host root and cannot drop -> never run
    (0, "         0     100000      65536\n", "drop"),   # rootless container: nobody is mapped, so drop
    (0, "", "drop"),                                      # no map information: assume real root, fail closed if the drop fails
])
def test_launcher_privilege_decision_table(euid, uid_map, want):
    decide, nobody = _decide()
    assert decide(euid, uid_map, nobody) == want


@pytest.mark.skipif(os.geteuid() != 0 or shutil.which("setpriv") is None, reason="needs root + setpriv to emulate a normal user")
def test_jobs_run_for_a_normal_user_inside_unshare_rn():
    """Regression: as a normal user the probe selects `unshare -rn`. The launcher used to call setgroups()/setuid(nobody)
    there, fail with EPERM and crash EVERY job (exit 1) while the sandbox still reported 'netns'."""
    import hvp
    src = str(Path(hvp.__file__).resolve().parent.parent)
    work = tempfile.mkdtemp(prefix="hvpnb-")
    os.chmod(work, 0o777)
    job = "import os, socket\nprint(os.getuid())\ntry:\n    socket.create_connection(('1.1.1.1', 80), timeout=2)\n    print('NET')\nexcept OSError:\n    print('NO_NET')\n"
    script = textwrap.dedent(f"""
        import json, sys
        sys.path.insert(0, {src!r})
        from hvp.runner.sandbox import Limits, LocalSandbox
        r = LocalSandbox(base_dir={work!r}).run({{"t.py": {job!r}}}, ["python3", "-I", "t.py"], Limits(wall_s=10),
                                                 require_net_isolation=True)
        print(json.dumps({{"ok": r.ok, "exit": r.exit_code, "out": r.stdout.split(), "iso": r.net_isolation, "err": r.stderr[-300:]}}))
    """)
    try:
        p = subprocess.run(["setpriv", "--reuid=1000", "--regid=1000", "--clear-groups", "python3", "-I", "-c", script],
                           capture_output=True, text=True, timeout=60)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if p.returncode != 0:
        if "network isolation unavailable" in p.stderr or "PermissionError" in p.stderr or "ModuleNotFoundError" in p.stderr:
            pytest.skip("this host cannot give a normal user a network namespace (or the repo is unreadable to uid 1000)")
        raise AssertionError(p.stderr[-500:])
    res = json.loads(p.stdout.strip().splitlines()[-1])
    assert res["ok"] and res["exit"] == 0 and res["iso"] == "netns", res
    assert "NO_NET" in res["out"] and "NET" not in res["out"], res
