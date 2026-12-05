"""Install the git hooks: pre-commit runs tools/secret_scan.py on the staged content; post-commit pushes the commit
to the private GitHub repository (owner, 2026-12-05: "push every commit to github from now on").

    python -B -I tools/install_hooks.py

Hooks live in .git/hooks and are not versioned, so run this after every fresh clone or worktree.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GITHUB_USER = "Jatinsingh212"  # owner of the private repository origin = github.com/Jatinsingh212/tender-radar

PRE_COMMIT = """#!/bin/sh
# Installed by tools/install_hooks.py: refuse commits that contain a credential value or token pattern.
# The scan prints file names and counts only, never values.
exec python -B -I "$(git rev-parse --show-toplevel)/tools/secret_scan.py" --staged
"""

# Pushes as GITHUB_USER whatever account the GitHub CLI has active, never forces, and never undoes the commit: a
# push that fails (offline, an amended commit that was already pushed) is reported, and the next push carries it.
POST_COMMIT = """#!/bin/sh
# Installed by tools/install_hooks.py: push every commit to the private GitHub repository (owner, 2026-12-05).
# Never forces. A failed push keeps the commit; the next commit's push carries it (DEPLOYMENT_GUIDE.md section 9).
branch=$(git symbolic-ref --quiet --short HEAD) || exit 0  # detached HEAD (rebase, bisect): nothing to push
git remote get-url origin >/dev/null 2>&1 || exit 0
token=$(gh auth token --user %(user)s 2>/dev/null)
if [ -z "$token" ]; then
    echo "GitHub: not pushed, the GitHub CLI has no %(user)s sign-in (gh auth login)"
    exit 0
fi
if out=$(GH_TOKEN="$token" GIT_TERMINAL_PROMPT=0 timeout 120 git push --quiet origin "$branch" 2>&1); then
    echo "GitHub: pushed $branch"
else
    echo "GitHub: push of $branch failed; the commit is kept and goes with the next push"
    echo "$out" | tail -n 3
fi
exit 0
""" % {"user": GITHUB_USER}

HOOKS = {"pre-commit": PRE_COMMIT, "post-commit": POST_COMMIT}


def main():
    git_dir = os.path.join(ROOT, ".git")
    if not os.path.isdir(git_dir):
        print("no .git folder: run git init first")
        return 1
    for name, body in HOOKS.items():
        path = os.path.join(git_dir, "hooks", name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(body)
        os.chmod(path, 0o755)
        print(f"installed {os.path.relpath(path, ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
