"""Install the git pre-commit hook that runs tools/secret_scan.py on the staged content.

    python -B -I tools/install_hooks.py

Hooks live in .git/hooks and are not versioned, so run this after every fresh clone or worktree.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = """#!/bin/sh
# Installed by tools/install_hooks.py: refuse commits that contain a credential value or token pattern.
# The scan prints file names and counts only, never values.
exec python -B -I "$(git rev-parse --show-toplevel)/tools/secret_scan.py" --staged
"""


def main():
    git_dir = os.path.join(ROOT, ".git")
    if not os.path.isdir(git_dir):
        print("no .git folder: run git init first")
        return 1
    path = os.path.join(git_dir, "hooks", "pre-commit")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(HOOK)
    os.chmod(path, 0o755)
    print(f"installed {os.path.relpath(path, ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
