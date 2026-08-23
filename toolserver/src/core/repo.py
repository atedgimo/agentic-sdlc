"""Git and GitHub plumbing for the git-backed workspace (step 11).

One clone per task under  $WORKSPACE/tasks/<task-id>  on branch  asdlc/<task-id>:

    clone(task_id, repo, base)   git clone --depth N --branch <base> <repo> tasks/<id> && git checkout -b asdlc/<id>
    apply(task_id, files)        write files into the clone and commit them ("seed: item files") — evaluation items
    accept(task_id, msg, push)   commit whatever the agents left in the tree, optionally push the branch (fast-forward only)
    reset(task_id, to)           git reset --hard <to> && git clean -fd — a rejected attempt leaves no trace
    pull_request(repo, …)        GitHub REST: get-or-create the branch's draft PR (title/body updated on repeat calls)
    diff(path, base) / log(path) read-only evidence for the Testing agent (tools git_diff / git_log)

The GitHub token is read from a file mounted from a Secret (GITHUB_TOKEN_FILE, default /etc/asdlc/github/token) or
from GITHUB_TOKEN (tests). It is passed to git per command as an `http.<host>/.extraheader` config — never written to
.git/config, never part of a remote URL, never echoed in an error message.
"""

from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from .workspace import MAX_OUTPUT_BYTES, WorkspaceError, rel, safe_path, tail, workspace_root

GIT_TIMEOUT = 60
CLONE_TIMEOUT = 180
TASKS_DIR = "tasks"
TASK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
REPO_NAME = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
DEFAULT_TOKEN_FILE = "/etc/asdlc/github/token"
MAX_DIFF_BYTES = 60 * 1024

_transport: httpx.BaseTransport | None = None  # tests plug an httpx.MockTransport in here


class GitError(RuntimeError):
    """A git or GitHub operation failed; the message is safe to show (no credentials)."""


@dataclass
class Remote:
    repo: str      # "owner/name" for GitHub, else a URL / path (tests)
    url: str       # what git clones from
    github: bool   # True when `repo` is owner/name on GITHUB_HOST


# ---- configuration ----------------------------------------------------------------------------
def github_host() -> str:
    return os.environ.get("GITHUB_HOST", "https://github.com").rstrip("/")


def github_api() -> str:
    return os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")


def target_repo() -> str | None:
    """TARGET_REPO, else the `repo` file of the mounted Secret (TARGET_REPO_FILE) — the user's own repository."""
    env = os.environ.get("TARGET_REPO")
    if env:
        return env.strip()
    path = Path(os.environ.get("TARGET_REPO_FILE", "/etc/asdlc/github/repo"))
    try:
        return path.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def target_base() -> str:
    return os.environ.get("TARGET_BASE", "main")


def token() -> str | None:
    env = os.environ.get("GITHUB_TOKEN")
    if env:
        return env.strip()
    path = Path(os.environ.get("GITHUB_TOKEN_FILE", DEFAULT_TOKEN_FILE))
    try:
        value = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return value or None


def remote(repo: str | None) -> Remote:
    name = repo or target_repo()
    if not name:
        raise GitError("no repository given and TARGET_REPO is not set")
    if REPO_NAME.match(name):
        return Remote(repo=name, url=f"{github_host()}/{name}.git", github=True)
    return Remote(repo=name, url=name, github=False)


def branch_name(task_id: str) -> str:
    return f"asdlc/{task_id}"


def branch_url(repo: str, branch: str) -> str | None:
    return f"{github_host()}/{repo}/tree/{branch}" if REPO_NAME.match(repo or "") else None


def git_env() -> dict[str, str]:
    name = os.environ.get("GIT_AUTHOR_NAME", "asdlc-coder")
    email = os.environ.get("GIT_AUTHOR_EMAIL", "coder@asdlc.local")
    return {
        "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email,
        "GIT_TERMINAL_PROMPT": "0",
    }


def _auth_args(rem: Remote) -> list[str]:
    """Per-command credential for GitHub over HTTPS (basic auth, token as the password)."""
    tok = token()
    if not rem.github or not tok:
        return []
    cred = base64.b64encode(f"x-access-token:{tok}".encode()).decode()
    return ["-c", f"http.{github_host()}/.extraheader=AUTHORIZATION: basic {cred}"]


# ---- running git ------------------------------------------------------------------------------
def git(args: list[str], cwd: Path, timeout: int = GIT_TIMEOUT, rem: Remote | None = None) -> str:
    """Run one git command; returns stdout+stderr (trimmed), raises GitError with that text on failure.
    The credential header never appears in the error (git does not echo config values)."""
    cmd = ["git", *(_auth_args(rem) if rem else []), *args]
    env = {**os.environ, **git_env()}
    try:
        proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise GitError(f"git {args[0]} timed out after {timeout}s") from None
    out = tail((proc.stdout or "") + (proc.stderr or ""), MAX_OUTPUT_BYTES)
    if proc.returncode != 0:
        raise GitError(f"git {args[0]} failed: {out.strip()[:600]}")
    return out


def task_dir(task_id: str, *, must_exist: bool = True) -> Path:
    if not TASK_ID.match(task_id or ""):
        raise WorkspaceError(f"invalid task id {task_id!r}")
    root = workspace_root()
    path = root / TASKS_DIR / task_id
    if must_exist and not (path / ".git").exists():
        raise WorkspaceError(f"no workspace clone for task {task_id!r}")
    return path


def head(cwd: Path) -> str:
    return git(["rev-parse", "HEAD"], cwd).strip()


# ---- lifecycle ---------------------------------------------------------------------------------
def clone(task_id: str, repo: str | None = None, base: str | None = None, depth: int = 50) -> dict[str, Any]:
    """Fresh clone of <repo>@<base> for the task on its own branch. Re-cloning an existing task directory replaces it
    (the orchestrator may retry a create)."""
    rem = remote(repo)
    base = base or target_base()
    dest = task_dir(task_id, must_exist=False)
    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    args = ["clone", "-q", "--branch", base, "--single-branch"]
    if depth:
        args += ["--depth", str(depth)]
    git([*args, rem.url, str(dest)], cwd=dest.parent, timeout=CLONE_TIMEOUT, rem=rem)
    branch = branch_name(task_id)
    git(["checkout", "-q", "-b", branch], dest)
    # --single-branch narrows the fetch refspec to <base>; widen it so `push -u` records the task branch's upstream
    git(["config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*"], dest)
    git(["config", "asdlc.repo", rem.repo], dest)
    git(["config", "asdlc.base", base], dest)
    return {"task_id": task_id, "dir": rel(dest), "branch": branch, "base": base, "repo": rem.repo, "head": head(dest),
            "branch_url": branch_url(rem.repo, branch)}


def _config(cwd: Path, key: str) -> str | None:
    try:
        return git(["config", "--get", key], cwd).strip() or None
    except GitError:
        return None


def status(task_id: str) -> dict[str, Any]:
    cwd = task_dir(task_id)
    porcelain = git(["status", "--porcelain"], cwd)
    try:
        ahead = int(git(["rev-list", "--count", "@{upstream}..HEAD"], cwd).strip() or 0)
        pushed = True
    except GitError:  # no upstream yet → never pushed
        ahead, pushed = int(git(["rev-list", "--count", "HEAD"], cwd).strip() or 0), False
    repo = _config(cwd, "asdlc.repo") or ""
    branch = git(["rev-parse", "--abbrev-ref", "HEAD"], cwd).strip()
    return {"task_id": task_id, "dir": rel(cwd), "repo": repo, "base": _config(cwd, "asdlc.base"), "branch": branch,
            "head": head(cwd), "dirty": bool(porcelain.strip()), "changed": [ln[3:] for ln in porcelain.splitlines() if ln.strip()],
            "ahead": ahead, "pushed": pushed, "branch_url": branch_url(repo, branch)}


def apply(task_id: str, files: dict[str, str], message: str | None = None) -> dict[str, Any]:
    """Write `files` (clone-relative path → content) and commit them — an evaluation item's project state."""
    cwd = task_dir(task_id)
    written: list[str] = []
    for path, content in (files or {}).items():
        target = safe_path(f"{rel(cwd)}/{path}")
        if cwd not in target.parents:
            raise WorkspaceError(f"path escapes the clone: {path!r}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(content), encoding="utf-8")
        written.append(path)
    committed = False
    if written:
        git(["add", "-A"], cwd)
        if git(["status", "--porcelain"], cwd).strip():
            git(["commit", "-q", "-m", message or f"seed: item files ({len(written)})"], cwd)
            committed = True
    return {"task_id": task_id, "written": written, "committed": committed, "head": head(cwd)}


def accept(task_id: str, message: str, push: bool = True) -> dict[str, Any]:
    """Commit the tree as it is (if anything changed) and, when asked, push the task branch. Fast-forward only: a
    diverged remote branch is an error, never force-pushed."""
    cwd = task_dir(task_id)
    committed = False
    git(["add", "-A"], cwd)
    if git(["status", "--porcelain"], cwd).strip():
        git(["commit", "-q", "-m", message], cwd)
        committed = True
    repo = _config(cwd, "asdlc.repo") or ""
    branch = git(["rev-parse", "--abbrev-ref", "HEAD"], cwd).strip()
    pushed = False
    if push:
        git(["push", "-q", "-u", "origin", branch], cwd, timeout=CLONE_TIMEOUT, rem=remote(repo))
        pushed = True
    return {"task_id": task_id, "head": head(cwd), "committed": committed, "pushed": pushed, "branch": branch,
            "branch_url": branch_url(repo, branch) if pushed else None}


def reset(task_id: str, to: str | None = None) -> dict[str, Any]:
    """Back to `to` (a commit the orchestrator accepted; HEAD when None): tracked changes, new files and later commits go."""
    cwd = task_dir(task_id)
    before = head(cwd)
    git(["reset", "-q", "--hard", to or "HEAD"], cwd)
    git(["clean", "-fdq"], cwd)
    return {"task_id": task_id, "head": head(cwd), "before": before}


def remove(task_id: str) -> bool:
    path = task_dir(task_id, must_exist=False)
    if not path.exists():
        return False
    shutil.rmtree(path)
    return True


def list_clones() -> list[dict[str, Any]]:
    root = workspace_root() / TASKS_DIR
    if not root.is_dir():
        return []
    out = []
    for p in sorted(root.iterdir()):
        if (p / ".git").exists():
            out.append({"task_id": p.name, "dir": rel(p), "modified": p.stat().st_mtime})
    return out


def reachable(repo: str | None = None, base: str | None = None) -> dict[str, Any]:
    """`git ls-remote` against the target — the health probe (bounded, no clone)."""
    rem = remote(repo)
    base = base or target_base()
    try:
        out = git(["ls-remote", "--heads", rem.url, base], cwd=workspace_root(), timeout=20, rem=rem)
        return {"repo": rem.repo, "base": base, "reachable": bool(out.strip()), "token": token() is not None,
                "detail": None if out.strip() else f"branch {base!r} not found"}
    except GitError as exc:
        return {"repo": rem.repo, "base": base, "reachable": False, "token": token() is not None, "detail": str(exc)[:300]}


# ---- GitHub pull requests ----------------------------------------------------------------------
def _github_client() -> httpx.Client:
    tok = token()
    if not tok:
        raise GitError("no GitHub token (mount the Secret or set GITHUB_TOKEN)")
    headers = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    return httpx.Client(base_url=github_api(), headers=headers, timeout=20.0, transport=_transport)


def pull_request(repo: str, branch: str, title: str, body: str, base: str | None = None, draft: bool = True) -> dict[str, Any]:
    """Get-or-create the branch's pull request (draft); an existing one gets the new title/body. Returns {url, number, created}."""
    if not REPO_NAME.match(repo or ""):
        raise GitError("pull requests need a GitHub repository (owner/name)")
    owner = repo.split("/", 1)[0]
    base = base or target_base()
    with _github_client() as gh:
        r = gh.get(f"/repos/{repo}/pulls", params={"head": f"{owner}:{branch}", "state": "all", "per_page": 5})
        _raise_for(r, "listing pull requests")
        existing = [p for p in r.json() if (p.get("head") or {}).get("ref") == branch]
        if existing:
            pr = existing[0]
            if pr.get("state") == "open":
                r = gh.patch(f"/repos/{repo}/pulls/{pr['number']}", json={"title": title[:250], "body": body})
                _raise_for(r, "updating the pull request")
                pr = r.json()
            return {"url": pr.get("html_url"), "number": pr.get("number"), "created": False, "state": pr.get("state")}
        r = gh.post(f"/repos/{repo}/pulls", json={"title": title[:250], "head": branch, "base": base, "body": body, "draft": draft})
        _raise_for(r, "creating the pull request")
        pr = r.json()
        return {"url": pr.get("html_url"), "number": pr.get("number"), "created": True, "state": pr.get("state")}


def _raise_for(r: httpx.Response, what: str) -> None:
    if r.status_code < 400:
        return
    try:
        msg = r.json().get("message") or r.text
        errors = r.json().get("errors") or []
        if errors:
            msg += " — " + "; ".join(str(e.get("message") or e) for e in errors)
    except Exception:
        msg = r.text
    raise GitError(f"GitHub refused {what} ({r.status_code}): {str(msg)[:300]}")


# ---- read-only evidence (tools) ---------------------------------------------------------------
def diff(path: str, base: str | None = None, max_bytes: int = MAX_DIFF_BYTES) -> dict[str, Any]:
    """Unified diff of the working tree against `base` (a commit; HEAD when None) plus the untracked files."""
    cwd = safe_path(path, must_exist=True)
    if not (cwd / ".git").exists():
        raise WorkspaceError(f"{rel(cwd)!r} is not a git repository")
    ref = base or "HEAD"
    try:
        git(["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], cwd)
    except GitError:
        raise WorkspaceError(f"unknown base commit {ref!r}") from None
    names = git(["diff", "--name-status", ref, "--"], cwd)
    files = [{"status": ln.split("\t")[0], "path": ln.split("\t")[-1]} for ln in names.splitlines() if ln.strip()]
    untracked = [ln[3:] for ln in git(["status", "--porcelain", "--untracked-files=all"], cwd).splitlines() if ln.startswith("??")]
    text = git(["diff", ref, "--"], cwd)
    data = text.encode("utf-8", errors="replace")
    truncated = len(data) > max_bytes
    if truncated:
        text = data[:max_bytes].decode("utf-8", errors="replace") + f"\n… [diff truncated at {max_bytes} bytes]"
    return {"project": rel(cwd), "base": ref, "head": head(cwd), "files": files, "untracked": untracked, "diff": text, "truncated": truncated}


def log(path: str, n: int = 10) -> list[dict[str, str]]:
    cwd = safe_path(path, must_exist=True)
    if not (cwd / ".git").exists():
        raise WorkspaceError(f"{rel(cwd)!r} is not a git repository")
    out = git(["log", f"-n{max(1, min(int(n), 100))}", "--format=%h%x1f%an%x1f%aI%x1f%s"], cwd)
    rows = []
    for ln in out.splitlines():
        parts = ln.split("\x1f")
        if len(parts) == 4:
            rows.append({"sha": parts[0], "author": parts[1], "date": parts[2], "subject": parts[3]})
    return rows
