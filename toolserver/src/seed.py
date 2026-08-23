#!/usr/bin/env python3
"""Seed the workspace with the sample project (idempotent).

    python src/seed.py            # copy seed/sample-project → $WORKSPACE/sample-project if missing
    python src/seed.py --force    # wipe and re-seed (used by `make workspace-reset`)
    python src/seed.py --force --apply -   # …then write the files given as JSON {path: content} on stdin (or a file path)
                                           # and commit them — an evaluation item's project state (step 10)

The copy is turned into a git repository with one "seed" commit so that the
Coder's git_commit tool has something to commit on top of.
"""

import argparse
import json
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
    parser.add_argument("--apply", metavar="JSON", help="after seeding, write these files (JSON object path → content; '-' = stdin), relative to the workspace root, and commit them")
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
    if args.apply:
        raw = sys.stdin.read() if args.apply == "-" else Path(args.apply).read_text()
        files = json.loads(raw or "{}")
        if not isinstance(files, dict):
            print("--apply expects a JSON object {path: content}", file=sys.stderr)
            return 2
        written = []
        for rel, content in files.items():
            dest = (workspace / rel).resolve()
            if workspace not in dest.parents:
                print(f"refusing to write outside the workspace: {rel}", file=sys.stderr)
                return 2
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(str(content), encoding="utf-8")
            written.append(rel)
        if written:
            for cmd in (["git", "add", "-A"], ["git", "commit", "-q", "--allow-empty", "-m", f"seed: item files ({len(written)})"]):
                subprocess.run(cmd, cwd=target, env=env, check=True, capture_output=True, text=True)
        print(f"applied {len(written)} file(s): {written}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
