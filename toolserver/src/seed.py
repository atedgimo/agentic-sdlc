#!/usr/bin/env python3
"""Seed the workspace with the sample project (idempotent).

    python src/seed.py            # copy seed/sample-project → $WORKSPACE/sample-project if missing
    python src/seed.py --force    # wipe and re-seed (used by `make workspace-reset`)

The copy is turned into a git repository with one "seed" commit so that the
Coder's git_commit tool has something to commit on top of.
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

SEED_DIR = Path(__file__).resolve().parent.parent / "seed" / "sample-project"
PROJECT_NAME = "sample-project"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--force", action="store_true", help="remove an existing copy first")
    args = parser.parse_args()

    workspace = Path(os.environ.get("WORKSPACE", "/workspace")).resolve()
    target = workspace / PROJECT_NAME
    if not SEED_DIR.is_dir():
        print(f"seed directory missing: {SEED_DIR}", file=sys.stderr)
        return 1
    if target.exists():
        if not args.force:
            print(f"{target} already exists — use --force to re-seed")
            return 0
        shutil.rmtree(target)
    workspace.mkdir(parents=True, exist_ok=True)
    shutil.copytree(SEED_DIR, target)

    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": os.environ.get("GIT_AUTHOR_NAME", "asdlc-seed"),
        "GIT_AUTHOR_EMAIL": os.environ.get("GIT_AUTHOR_EMAIL", "seed@asdlc.local"),
        "GIT_COMMITTER_NAME": os.environ.get("GIT_COMMITTER_NAME", "asdlc-seed"),
        "GIT_COMMITTER_EMAIL": os.environ.get("GIT_COMMITTER_EMAIL", "seed@asdlc.local"),
    }
    for cmd in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"], ["git", "commit", "-q", "-m", "seed: sample-project with 2 failing tests"]):
        subprocess.run(cmd, cwd=target, env=env, check=True, capture_output=True, text=True)
    print(f"seeded {target} (git repo, 1 commit): {sorted(p.name for p in target.iterdir() if p.name != '.git')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
