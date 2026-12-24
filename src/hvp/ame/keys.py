"""Key resolution for the gateway (M1a-lite). `key_ref` is `env:NAME` or `file:NAME`.

File keys live in a private directory (default ~/.hvp/keys), one file per key, mode 0600; a key file readable by group or
others is REFUSED. Names are validated. A key is never printed, logged, put in an exception message, or returned by any
listing. NOTE: files are not encrypted at rest - the protection is the OS user + file mode (the dedicated WSL2 distro)."""
from __future__ import annotations

import os
import re
import stat
from collections.abc import Mapping
from pathlib import Path

_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


class KeyUnavailable(Exception):
    pass


class KeyResolver:
    def __init__(self, env: Mapping[str, str] | None = None, key_dir: str | Path | None = None) -> None:
        self.env = env if env is not None else os.environ
        self.key_dir = Path(key_dir) if key_dir else Path.home() / ".hvp" / "keys"

    @staticmethod
    def _check(name: str) -> str:
        if not _NAME.match(name):
            raise KeyUnavailable("invalid key name")
        return name

    def get(self, key_ref: str) -> str:
        scheme, _, name = key_ref.partition(":")
        if scheme == "none":  # keyless endpoint (anonymous free tiers): no Authorization header is sent
            return ""
        name = self._check(name)
        if scheme == "env":
            val = self.env.get(name, "")
            if not val:
                raise KeyUnavailable(f"environment variable {name} is not set")
            return val.strip()
        if scheme == "file":
            path = self.key_dir / name
            try:
                st = path.stat()
            except FileNotFoundError:
                raise KeyUnavailable(f"key file {name} not found") from None
            if st.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
                raise KeyUnavailable(f"key file {name} must be private (chmod 600)")
            val = path.read_text(encoding="utf-8").strip()
            if not val:
                raise KeyUnavailable(f"key file {name} is empty")
            return val
        raise KeyUnavailable("unsupported key_ref scheme (use env: or file:)")

    def set(self, name: str, value: str, overwrite: bool = False) -> None:
        name = self._check(name)
        value = value.strip()
        if not value or len(value) > 4096 or "\n" in value or "\r" in value:
            raise KeyUnavailable("invalid key value")
        self.key_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.key_dir, 0o700)
        path = self.key_dir / name
        if path.exists() and not overwrite:
            raise KeyUnavailable(f"key {name} already exists (use overwrite)")
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(value + "\n")
        os.chmod(path, 0o600)

    def names(self) -> list[str]:
        return sorted(p.name for p in self.key_dir.iterdir() if p.is_file() and _NAME.match(p.name)) if self.key_dir.exists() else []

    def remove(self, name: str) -> bool:
        path = self.key_dir / self._check(name)
        if path.exists():
            path.unlink()
            return True
        return False
