"""Minimal, dependency-free ``.env``-style file loader for LLM config
(docs/04-llm-plugin.md). Deliberately not the third-party python-dotenv
package -- ION_ACT_LLM_* variables are flat KEY=VALUE pairs; no need for
its quoting/interpolation/export-prefix semantics.
"""

from __future__ import annotations

import os
from pathlib import Path


def load_env_file(path: Path) -> None:
    """Reads KEY=VALUE lines from `path` into os.environ, if the file
    exists. Never overwrites a variable already set in the real
    environment -- a real env var always wins over the file, matching the
    usual .env convention. Blank lines and lines starting with '#' are
    ignored; no quoting, escaping, or interpolation -- a value needing any
    of that should be set directly in the environment instead.
    """
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if key and key not in os.environ:
            os.environ[key] = value
