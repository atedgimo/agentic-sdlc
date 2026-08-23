"""Step 11 — the git-backed workspace: per-task clones, accept (commit + push), reset (rollback), pull requests,
and the read-only git tools. A local bare repository stands in for GitHub; the PR API is an httpx mock."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from core import repo  # noqa: E402
from core.errors import ToolError  # noqa: E402
from core.server import DynamicMCPServer  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "seed" / "sample-project"


@pytest.fixture(scope="module")
def server() -> DynamicMCPServer:
    s = DynamicMCPServer(name="test-toolserver", tools_dir="src/tools")
    s.load_tools()
    return s


@pytest.fixture(scope="module")
def tools(server: DynamicMCPServer) -> dict:
    return server.get_tools_sync()


@pytest.fixture()
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setenv("WORKSPACE", str(ws))
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("TARGET_REPO", raising=False)
    monkeypatch.setenv("GITHUB_TOKEN_FILE", str(tmp_path / "no-token"))
    monkeypatch.setenv("TARGET_REPO_FILE", str(tmp_path / "no-repo"))
    return ws


@pytest.fixture()
def remote(tmp_path: Path) -> str:
    """A bare 'GitHub' with the sample project on main."""
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    seed = tmp_path / "seed"
    shutil.copytree(SEED, seed)
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "seed: sample-project"],
                 ["remote", "add", "origin", f"file://{bare}"], ["push", "-q", "origin", "main"]):
        repo.git(args, seed)
    return f"file://{bare}"


@pytest.fixture()
async def client(server: DynamicMCPServer):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.mcp.http_app()), base_url="http://toolserver") as c:
        yield c


def remote_head(remote: str, branch: str) -> str | None:
    out = subprocess.run(["git", "--git-dir", remote.removeprefix("file://"), "rev-parse", "--verify", "-q", f"refs/heads/{branch}"],
                         capture_output=True, text=True)
    return out.stdout.strip() or None


async def test_clone_accept_push_reset_lifecycle(client: httpx.AsyncClient, tools: dict, workspace: Path, remote: str) -> None:
    r = await client.post("/workspace/tasks/t1", json={"repo": remote, "base": "main"})
    assert r.status_code == 200, r.text
    created = r.json()
    assert created["dir"] == "tasks/t1" and created["branch"] == "asdlc/t1" and len(created["head"]) == 40
    assert (workspace / "tasks" / "t1" / "calc.py").exists() and created["branch_url"] is None  # not a GitHub repo
    head0 = created["head"]

    st = (await client.get("/workspace/tasks/t1")).json()
    assert st["branch"] == "asdlc/t1" and st["dirty"] is False and st["pushed"] is False and st["repo"] == remote

    # an evaluation item's files land as one commit
    r = await client.post("/workspace/tasks/t1/apply", json={"files": {"calc.py": "def add(a, b):\n    return a + b\n", "tests/test_x.py": "def test_x():\n    assert True\n"}})
    assert r.json()["committed"] is True and r.json()["written"] == ["calc.py", "tests/test_x.py"] and r.json()["head"] != head0
    head1 = r.json()["head"]
    assert (await client.post("/workspace/tasks/t1/apply", json={"files": {}})).json() == {"task_id": "t1", "written": [], "committed": False, "head": head1}

    # the Coder works through the tools, the orchestrator accepts: commit + push, fast-forward
    tools["write_file"].fn("tasks/t1/calc.py", "def add(a, b):\n    return a + b\n\n\ndef multiply(a, b):\n    return a * b\n")
    r = await client.post("/workspace/tasks/t1/accept", json={"message": "implement: multiply", "push": True})
    assert r.status_code == 200, r.text
    accepted = r.json()
    assert accepted["committed"] is True and accepted["pushed"] is True and accepted["head"] != head1
    assert remote_head(remote, "asdlc/t1") == accepted["head"]
    assert remote_head(remote, "main") != accepted["head"]  # main untouched
    st = (await client.get("/workspace/tasks/t1")).json()
    assert st["pushed"] is True and st["ahead"] == 0 and st["dirty"] is False

    # a rejected attempt: a stray file, an edit and even a local commit are rolled back to the accepted head
    tools["write_file"].fn("tasks/t1/junk.py", "x = 1\n")
    tools["write_file"].fn("tasks/t1/calc.py", "broken")
    assert tools["git_commit"].fn("oops", "tasks/t1")["commit"]
    assert (await client.get("/workspace/tasks/t1")).json()["ahead"] == 1
    r = await client.post("/workspace/tasks/t1/reset", json={"to": accepted["head"]})
    assert r.json()["head"] == accepted["head"]
    assert not (workspace / "tasks" / "t1" / "junk.py").exists()
    assert "multiply" in (workspace / "tasks" / "t1" / "calc.py").read_text()
    assert remote_head(remote, "asdlc/t1") == accepted["head"]  # the rejected commit never reached the remote

    # accept without push (evaluation runs) only commits
    tools["write_file"].fn("tasks/t1/README.md", "# calc\n")
    r = await client.post("/workspace/tasks/t1/accept", json={"message": "docs", "push": False})
    assert r.json()["committed"] is True and r.json()["pushed"] is False
    assert remote_head(remote, "asdlc/t1") == accepted["head"]

    # read-only evidence for the Testing agent
    tools["write_file"].fn("tasks/t1/calc.py", "def add(a, b):\n    return a + b\n\n\ndef multiply(a, b):\n    return a * b\n\n\ndef power(a, b):\n    return a ** b\n")
    tools["write_file"].fn("tasks/t1/tests/test_new.py", "def test_new():\n    assert True\n")
    d = tools["git_diff"].fn("tasks/t1", base=accepted["head"])
    assert [f["path"] for f in d["files"]] == ["README.md", "calc.py"] and d["untracked"] == ["tests/test_new.py"]
    assert "+def power" in d["diff"] and d["base"] == accepted["head"] and d["truncated"] is False
    log = tools["git_log"].fn("tasks/t1", n=3)
    assert [c["subject"] for c in log] == ["docs", "implement: multiply", "seed: item files (2)"]
    with pytest.raises(ToolError, match="unknown base commit"):
        tools["git_diff"].fn("tasks/t1", base="0000000")
    with pytest.raises(ToolError, match="not a git repository"):
        tools["git_log"].fn(".")

    # a second task is its own clone, and clones can be listed and removed
    assert (await client.post("/workspace/tasks/t2", json={"repo": remote})).status_code == 200
    assert [t["task_id"] for t in (await client.get("/workspace/tasks")).json()["tasks"]] == ["t1", "t2"]
    assert (await client.delete("/workspace/tasks/t1")).json() == {"task_id": "t1", "removed": True}
    assert (await client.delete("/workspace/tasks/t1")).json()["removed"] is False
    assert (await client.get("/workspace/tasks/t1")).status_code == 404


async def test_re_creating_a_task_replaces_the_clone(client: httpx.AsyncClient, workspace: Path, remote: str) -> None:
    assert (await client.post("/workspace/tasks/t9", json={"repo": remote})).status_code == 200
    (workspace / "tasks" / "t9" / "leftover.txt").write_text("x")
    assert (await client.post("/workspace/tasks/t9", json={"repo": remote})).status_code == 200
    assert not (workspace / "tasks" / "t9" / "leftover.txt").exists()


async def test_errors_are_json_and_never_touch_the_tree(client: httpx.AsyncClient, workspace: Path, remote: str) -> None:
    assert (await client.post("/workspace/tasks/../etc", json={"repo": remote})).status_code in (400, 404)
    assert (await client.post("/workspace/tasks/bad id", json={"repo": remote})).status_code == 400
    assert (await client.get("/workspace/tasks/nope")).status_code == 404
    r = await client.post("/workspace/tasks/t3", json={})  # no repo anywhere
    assert r.status_code == 409 and "TARGET_REPO" in r.json()["error"]
    assert (await client.post("/workspace/tasks/t3", json={"repo": remote, "base": "no-such-branch"})).status_code == 409
    assert (await client.post("/workspace/tasks/t3", json={"repo": remote})).status_code == 200
    r = await client.post("/workspace/tasks/t3/apply", json={"files": {"../escape.py": "x"}})
    assert r.status_code == 400 and not (workspace / "tasks" / "escape.py").exists()
    r = await client.post("/workspace/tasks/t3/pr", json={"title": "t"})
    assert r.status_code == 409 and "GitHub repository" in r.json()["error"]
    h = (await client.get("/workspace/health")).json()
    assert h["reachable"] is False and h["token"] is False and h["clones"] == 1
    h = (await client.get("/workspace/health", params={"repo": remote})).json()
    assert h["reachable"] is True and h["base"] == "main"


def test_remote_and_credentials(workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gh = repo.remote("atedgimo/asdlc-sample-calc")
    assert gh.github and gh.url == "https://github.com/atedgimo/asdlc-sample-calc.git"
    assert repo.branch_url("atedgimo/asdlc-sample-calc", "asdlc/abc") == "https://github.com/atedgimo/asdlc-sample-calc/tree/asdlc/abc"
    local = repo.remote("file:///tmp/x.git")
    assert not local.github and repo.branch_url(local.repo, "b") is None
    assert repo._auth_args(gh) == []  # no token → no header
    (tmp_path / "tok").write_text("ghp_secret123\n")
    monkeypatch.setenv("GITHUB_TOKEN_FILE", str(tmp_path / "tok"))
    args = repo._auth_args(gh)
    assert args[0] == "-c" and args[1].startswith("http.https://github.com/.extraheader=AUTHORIZATION: basic ")
    assert "ghp_secret123" not in args[1] and repo._auth_args(local) == []
    (tmp_path / "repo").write_text("owner/name\n")
    monkeypatch.setenv("TARGET_REPO_FILE", str(tmp_path / "repo"))
    assert repo.target_repo() == "owner/name" and repo.remote(None).repo == "owner/name"
    with pytest.raises(repo.GitError, match="TARGET_REPO"):
        monkeypatch.setenv("TARGET_REPO_FILE", str(tmp_path / "missing"))
        repo.remote(None)


def test_pull_request_is_get_or_create_with_the_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "tok-1")
    calls: list[tuple[str, str, dict]] = []
    existing: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}") if request.content else {}
        calls.append((request.method, str(request.url), body))
        assert request.headers["Authorization"] == "Bearer tok-1"
        if request.method == "GET":
            return httpx.Response(200, json=existing)
        if request.method == "POST":
            pr = {"number": 7, "html_url": "https://github.com/o/r/pull/7", "state": "open", "head": {"ref": body["head"]}}
            existing.append(pr)
            return httpx.Response(201, json=pr)
        return httpx.Response(200, json={**existing[0], "title": body["title"]})

    monkeypatch.setattr(repo, "_transport", httpx.MockTransport(handler))
    out = repo.pull_request("o/r", "asdlc/t1", "Add power", "body", base="main")
    assert out == {"url": "https://github.com/o/r/pull/7", "number": 7, "created": True, "state": "open"}
    assert calls[0][0] == "GET" and "head=o%3Aasdlc%2Ft1" in calls[0][1]
    assert calls[1][0] == "POST" and calls[1][2] == {"title": "Add power", "head": "asdlc/t1", "base": "main", "body": "body", "draft": True}
    again = repo.pull_request("o/r", "asdlc/t1", "Add power (final)", "new body")
    assert again["created"] is False and again["number"] == 7 and calls[-1][0] == "PATCH" and calls[-1][2]["body"] == "new body"

    def refuse(request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={"message": "Validation Failed", "errors": [{"message": "No commits between main and asdlc/t2"}]})

    monkeypatch.setattr(repo, "_transport", httpx.MockTransport(refuse))
    with pytest.raises(repo.GitError, match="No commits between"):
        repo.pull_request("o/r", "asdlc/t2", "t", "b")
    monkeypatch.delenv("GITHUB_TOKEN")
    with pytest.raises(repo.GitError, match="no GitHub token"):
        repo.pull_request("o/r", "asdlc/t2", "t", "b")
