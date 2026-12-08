#!/usr/bin/env python3
"""Install the data-hygiene pre-commit hook into .git/hooks (no pre-commit framework needed).

Usage: py -3.12 scripts/install_hooks.py
"""

from __future__ import annotations

import stat
import subprocess
import sys
from pathlib import Path

HOOK = """#!/bin/sh
# Installed by scripts/install_hooks.py - data hygiene (docs/plan.md section 15)
repo_root="$(git rev-parse --show-toplevel)"
for candidate in python3 python "py -3.12"; do
  if $candidate -c "import sys" >/dev/null 2>&1; then
    exec $candidate "$repo_root/scripts/hygiene_check.py"
  fi
done
echo "hygiene_check: no Python interpreter found" >&2
exit 1
"""


def hooks_dir() -> Path:
    out = subprocess.run(["git", "rev-parse", "--git-path", "hooks"], check=True, capture_output=True, text=True)
    return Path(out.stdout.strip()).resolve()


def install(target_dir: Path | None = None) -> Path:
    target_dir = target_dir or hooks_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    hook = target_dir / "pre-commit"
    hook.write_text(HOOK, encoding="utf-8", newline="\n")
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return hook


def main() -> int:
    hook = install()
    print(f"pre-commit hook installed: {hook}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
