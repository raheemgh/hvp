"""Local development sandbox (fallback backend, spec 05 section 3.2).

IMPORTANT: this is NOT the production isolation boundary. The production boundary is the
dedicated WSL2 distro (no keys, automount/interop off, firewalled VM). This backend gives
defence in depth on a developer machine: unprivileged user, resource limits, a network
namespace when available, stripped environment, per-job disposable workspace, capped I/O.
It cannot restrict filesystem *reads*; the Python runner adds a best-effort tripwire only.
"""
from __future__ import annotations

import os
import resource
import shutil
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from hvp.core.safepath import is_safe_path

from .guard import get_guard

NOBODY = 65534

# What the launcher does about privileges, as source text: the very same code runs inside every job
# (`python3 -I -c`) and is exec'd by the unit tests, so the decision table cannot drift from what runs.
#   drop   - real root (or a namespace that can map the target uid): drop to `nobody`; a failed drop aborts the job.
#   keep   - not root, or euid 0 is only an *unprivileged user mapped to 0* (`unshare -rn` run by a normal user, the
#            WSL2 case): there is no host privilege to drop and setgroups()/setuid(nobody) would fail with EPERM.
#   refuse - euid 0 that may be host root yet cannot be dropped (e.g. `sudo unshare -rn`): never run the job as root.
_DECIDE_SRC = '''
def decide(euid, uid_map, target):
    if euid != 0:
        return "keep"
    rows = []
    for ln in uid_map.splitlines():
        p = ln.split()
        if len(p) == 3 and all(x.isdigit() for x in p):
            rows.append((int(p[0]), int(p[1]), int(p[2])))
    if not rows:
        return "drop"
    if any(i <= target < i + n for i, _o, n in rows):
        return "drop"
    if any(i == 0 and o != 0 for i, o, _n in rows):
        return "keep"
    return "refuse"
'''
_LAUNCHER = (
    "import os,sys\n"
    + _DECIDE_SRC
    + "try:\n"
    "    _m = open('/proc/self/uid_map').read()\n"
    "except OSError:\n"
    "    _m = ''\n"
    f"_d = decide(os.geteuid(), _m, {NOBODY})\n"
    "if _d == 'refuse':\n"
    "    sys.stderr.write('hvp sandbox: refusing to run as a possible host root that cannot drop privileges\\n')\n"
    "    sys.exit(97)\n"
    "if _d == 'drop':\n"
    f"    os.setgroups([]); os.setgid({NOBODY}); os.setuid({NOBODY})\n"
    "os.execvp(sys.argv[1], sys.argv[1:])\n"
)
_JOB_PATH = "/usr/local/bin:/usr/bin:/bin"


def tool_available(name: str) -> bool:
    return shutil.which(name) is not None


def resolve_tool(name: str) -> str:
    """Absolute path of a tool as the *parent* sees it. Jobs run with the stripped PATH above, so a bare name that only
    the parent's PATH knows (`ruff` inside a venv, `node` from nvm) would fail inside the job. Falls back to the bare name."""
    return shutil.which(name) or name


@dataclass(frozen=True)
class Limits:
    cpu_s: int = 10
    mem_mb: int = 512
    wall_s: float = 20.0
    fsize_mb: int = 8
    nproc: int = 512  # RLIMIT_NPROC counts every process/thread of the user (also your shell and the parallel workers)
    nofile: int = 256
    out_cap: int = 100_000
    limit_as: bool = True  # RLIMIT_AS breaks V8/node; disable for node jobs


@dataclass
class JobResult:
    exit_code: int | None
    timed_out: bool
    killed_by_signal: str | None
    stdout: str
    stderr: str
    truncated: bool
    wall_s: float
    net_isolation: str
    files: dict[str, str] = field(default_factory=dict)
    workspace_destroyed: bool = False

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and self.killed_by_signal is None


def _probe_netns() -> list[str] | None:
    """First `unshare` prefix under which the *real launch path* works. The probe runs the launcher itself (privilege
    decision included), so a prefix that creates a namespace but then breaks every job is never reported as isolation."""
    for prefix in (["unshare", "-n", "--"], ["unshare", "-rn", "--"]):
        try:
            r = subprocess.run([*prefix, "python3", "-I", "-c", _LAUNCHER, "true"], capture_output=True, timeout=10,
                               env={"PATH": _JOB_PATH}, stdin=subprocess.DEVNULL)
            if r.returncode == 0:
                return prefix
        except (OSError, subprocess.TimeoutExpired):
            continue
    return None


class LocalSandbox:
    def __init__(self, base_dir: str | None = None) -> None:
        self.base_dir = base_dir
        self._netns = _probe_netns()
        self.net_isolation = "netns" if self._netns else "none"

    def capabilities(self) -> dict[str, object]:
        return {"backend": "local_dev", "net_isolation": self.net_isolation, "drops_privileges": os.geteuid() == 0,
                "fs_read_isolation": False, "production_boundary": False}

    def run(self, files: dict[str, str], argv: list[str], limits: Limits | None = None,
            collect: list[str] | None = None, require_net_isolation: bool = False) -> JobResult:
        """Runs one job. With a resource guard configured in the environment (hvp.runner.guard) the number of simultaneous jobs
        is capped and a job waits while the machine is short of RAM / CPU; without one this is exactly `_run`."""
        guard = get_guard()
        if guard is None:
            return self._run(files, argv, limits, collect, require_net_isolation)
        with guard.slot():
            return self._run(files, argv, limits, collect, require_net_isolation, nice=guard.nice)

    def _run(self, files: dict[str, str], argv: list[str], limits: Limits | None = None,
             collect: list[str] | None = None, require_net_isolation: bool = False, nice: int = 0) -> JobResult:
        limits = limits or Limits()
        if require_net_isolation and self.net_isolation != "netns":
            raise RuntimeError("network isolation unavailable; refusing to run (spec 06 rule 2)")
        for rel in files:
            if not is_safe_path(rel):
                raise ValueError(f"unsafe workspace path: {rel!r}")
        ws = Path(tempfile.mkdtemp(prefix="hvpjob-", dir=self.base_dir))
        iodir = Path(tempfile.mkdtemp(prefix="hvpio-", dir=self.base_dir))
        try:
            for rel, content in files.items():
                p = ws / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")
            if os.geteuid() == 0:
                for root in (ws, iodir):
                    for dp, _dns, fns in os.walk(root):
                        os.chown(dp, NOBODY, NOBODY)
                        for n in fns:
                            os.chown(os.path.join(dp, n), NOBODY, NOBODY)
            out_f, err_f = iodir / "out", iodir / "err"
            with out_f.open("wb") as fo, err_f.open("wb") as fe:
                fo.flush()
                if os.geteuid() == 0:
                    os.chown(out_f, NOBODY, NOBODY)
                    os.chown(err_f, NOBODY, NOBODY)
                cmd = ([*self._netns] if self._netns else []) + ["python3", "-I", "-c", _LAUNCHER, *argv]
                env = {"PATH": _JOB_PATH, "LANG": "C.UTF-8", "HOME": str(ws), "TMPDIR": str(ws),
                       "PYTHONHASHSEED": "0", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}

                def _pre() -> None:
                    os.setsid()
                    if nice > 0:
                        os.nice(nice)
                    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
                    resource.setrlimit(resource.RLIMIT_CPU, (limits.cpu_s, limits.cpu_s + 1))
                    fs = limits.fsize_mb * 1024 * 1024
                    resource.setrlimit(resource.RLIMIT_FSIZE, (fs, fs))
                    resource.setrlimit(resource.RLIMIT_NOFILE, (limits.nofile, limits.nofile))
                    resource.setrlimit(resource.RLIMIT_NPROC, (limits.nproc, limits.nproc))
                    if limits.limit_as:
                        m = limits.mem_mb * 1024 * 1024
                        resource.setrlimit(resource.RLIMIT_AS, (m, m))

                t0 = time.monotonic()
                proc = subprocess.Popen(cmd, cwd=ws, env=env, stdin=subprocess.DEVNULL, stdout=fo, stderr=fe, preexec_fn=_pre)
                timed_out = False
                try:
                    proc.wait(timeout=limits.wall_s)
                except subprocess.TimeoutExpired:
                    timed_out = True
                finally:
                    for _ in range(5):  # repeat: a fork bomb can spawn members while the first kill lands
                        try:
                            os.killpg(proc.pid, signal.SIGKILL)
                        except (ProcessLookupError, PermissionError):
                            break
                        time.sleep(0.02)
                    proc.wait()
                wall = time.monotonic() - t0
            rc = proc.returncode
            sig = signal.Signals(-rc).name if rc is not None and rc < 0 else None
            if timed_out:
                sig = sig or "SIGKILL"

            def _tail(p: Path) -> tuple[str, bool]:
                size = p.stat().st_size
                with p.open("rb") as fh:
                    if size > limits.out_cap:
                        fh.seek(size - limits.out_cap)
                    return fh.read().decode("utf-8", "replace"), size > limits.out_cap

            so, t1 = _tail(out_f)
            se, t2 = _tail(err_f)
            got: dict[str, str] = {}
            for rel in collect or []:
                if is_safe_path(rel) and (ws / rel).is_file() and not (ws / rel).is_symlink():
                    got[rel] = (ws / rel).read_text(encoding="utf-8", errors="replace")[:5_000_000]
            return JobResult(rc if not timed_out else None, timed_out, sig, so, se, t1 or t2, wall, self.net_isolation, got)
        finally:
            shutil.rmtree(ws, ignore_errors=True)
            shutil.rmtree(iodir, ignore_errors=True)
