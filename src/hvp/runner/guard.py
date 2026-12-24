"""Keeps the machine usable while many sandbox jobs run (an 8 GB laptop, WSL2 limited to ~half of the RAM).

Per-job limits (CPU, memory, wall clock) already exist in `Limits`; what was missing is a limit on the SUM. Three knobs,
all optional and all read from the environment (so they live in `.env`):
  HVP_MAX_JOBS      at most N sandbox jobs at the same time, process-wide (0 = unlimited)
  HVP_MIN_FREE_MB   do not START a job while less than this much RAM is available (0 = off)
  HVP_MAX_LOAD      do not START a job while load-average-1min / CPU count is above this (0 = off)
  HVP_JOB_NICE      run jobs with this much lower priority so the desktop stays responsive (0 = off)
  HVP_GUARD_MAX_WAIT_S  longest wait for headroom per job (default 30); then the job runs anyway and the event is counted,
                        never hidden: a guard that can deadlock a run is worse than none.
With none of them set there is no guard at all (library and tests behave exactly as before)."""
from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager


def _mem_available_mb() -> float | None:
    try:
        with open("/proc/meminfo", encoding="ascii") as fh:
            for ln in fh:
                if ln.startswith("MemAvailable:"):
                    return int(ln.split()[1]) / 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def _load_per_cpu() -> float | None:
    try:
        return os.getloadavg()[0] / max(1, os.cpu_count() or 1)
    except OSError:
        return None


class ResourceGuard:
    def __init__(self, max_jobs: int = 0, min_free_mb: float = 0, max_load: float = 0.0, nice: int = 0, max_wait_s: float = 30.0, *,
                 mem_available_mb: Callable[[], float | None] = _mem_available_mb, load_per_cpu: Callable[[], float | None] = _load_per_cpu,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic) -> None:
        self.max_jobs, self.min_free_mb, self.max_load, self.nice, self.max_wait_s = max_jobs, min_free_mb, max_load, nice, max_wait_s
        self._sem = threading.BoundedSemaphore(max_jobs) if max_jobs > 0 else None
        self._mem, self._load, self._sleep, self._clock = mem_available_mb, load_per_cpu, sleep, clock
        self._lock = threading.Lock()
        self._stats = {"jobs": 0, "pressure_waits": 0, "waited_s": 0.0, "gave_up": 0}

    def stats(self) -> dict[str, float]:
        with self._lock:
            return dict(self._stats)

    def _pressure(self) -> bool:
        if self.min_free_mb > 0:
            mem = self._mem()
            if mem is not None and mem < self.min_free_mb:
                return True
        if self.max_load > 0:
            load = self._load()
            if load is not None and load > self.max_load:
                return True
        return False

    def _wait_for_headroom(self) -> None:
        start = self._clock()
        waited = False
        while self._pressure():
            waited = True
            if self._clock() - start >= self.max_wait_s:
                with self._lock:
                    self._stats["gave_up"] += 1
                break
            self._sleep(0.25)
        with self._lock:
            self._stats["jobs"] += 1
            if waited:
                self._stats["pressure_waits"] += 1
                self._stats["waited_s"] += self._clock() - start

    @contextmanager
    def slot(self) -> Iterator[None]:
        if self._sem is not None:
            self._sem.acquire()
        try:
            self._wait_for_headroom()
            yield
        finally:
            if self._sem is not None:
                self._sem.release()


def _num(env: Mapping[str, str], name: str, cast: Callable[[str], float], what: str) -> float:
    raw = (env.get(name) or "").strip()
    if not raw:
        return 0
    try:
        v = cast(raw)
    except ValueError:
        raise ValueError(f"{name} must be {what}, got {raw!r}") from None
    if v < 0:
        raise ValueError(f"{name} must not be negative")
    return v


_CACHE: dict[tuple[float, ...], ResourceGuard] = {}
_CACHE_LOCK = threading.Lock()


def get_guard(env: Mapping[str, str] | None = None) -> ResourceGuard | None:
    """The process-wide guard described by the environment (one instance per distinct setting), or None when nothing is set.
    Raises ValueError for a malformed value so the CLI can reject it up front."""
    env = os.environ if env is None else env
    settings = (int(_num(env, "HVP_MAX_JOBS", int, "a whole number")), _num(env, "HVP_MIN_FREE_MB", float, "a number of MB"),
                _num(env, "HVP_MAX_LOAD", float, "a number such as 0.9"), int(_num(env, "HVP_JOB_NICE", int, "a whole number such as 5")),
                _num(env, "HVP_GUARD_MAX_WAIT_S", float, "seconds") or 30.0)
    if not any(settings[:4]):
        return None
    with _CACHE_LOCK:
        if settings not in _CACHE:
            _CACHE[settings] = ResourceGuard(int(settings[0]), settings[1], settings[2], int(settings[3]), settings[4])
        return _CACHE[settings]
