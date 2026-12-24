"""A tiny `.env` loader (no dependency). Lines are `NAME=value`; `#` comments, `export NAME=value` and quoted values are
accepted. Variables already present in the real environment WIN (so `HVP_X=1 hvp ...` still overrides the file), and empty
values are skipped (a blank placeholder such as `GROQ_API_KEY=` must not shadow anything). Values are never returned,
printed or put in a warning - only variable names."""
from __future__ import annotations

import os
import re
import stat
from collections.abc import MutableMapping
from dataclasses import dataclass, field
from pathlib import Path

_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass
class EnvLoad:
    loaded: list[str] = field(default_factory=list)
    kept_from_environment: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def parse_env_text(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        name, sep, value = line.partition("=")
        name, value = name.strip(), value.strip()
        if not sep or not _NAME.match(name):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].rstrip()
        if value:
            out[name] = value
    return out


def load_env_file(path: str | Path, environ: MutableMapping[str, str] | None = None, override: bool = False) -> EnvLoad:
    environ = os.environ if environ is None else environ
    res = EnvLoad()
    p = Path(path)
    st = p.stat()  # FileNotFoundError is the caller's decision (a missing default .env is normal)
    if st.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        res.warnings.append(f"{p} is readable by other users (it holds API keys): run `chmod 600 {p}` "
                            "(files on /mnt/c always look like this: keep the .env inside the Linux home instead)")
    for name, value in parse_env_text(p.read_text(encoding="utf-8")).items():
        if name in environ and not override:
            res.kept_from_environment.append(name)
            continue
        environ[name] = value
        res.loaded.append(name)
    return res
