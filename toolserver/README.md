# toolserver — the agents' MCP tools and the git-backed workspace

A tiny MCP server (fastmcp 3, scaffolded and deployed with **kmcp**) that gives the agents seven tools on one
directory, the *workspace* (`/workspace` in-cluster, a PVC). Everything the model can do to files goes through here, so
the agent's "decision space" is enforced in code, not only in the prompt. Since step 11 the workspace holds **one git
clone per task** (`/workspace/tasks/<task-id>`, branch `asdlc/<task-id>`) of the user's own target repository, driven by
the orchestrator through plain HTTP routes that live next to `/mcp` on the same app.

| Tool | Does | Guard rails |
|---|---|---|
| `list_files(path=".", max_depth=3)` | list files/dirs (dirs end with `/`) | skips `.git`, `__pycache__`, `.venv` |
| `read_file(path)` | return a text file | ≤ 200 KB |
| `write_file(path, content)` | create/overwrite with the **complete** content | parents created; inside workspace only; returns a diffstat |
| `run_pytest(path=".", extra_args=[])` | `python -m pytest -q` on a project dir or test file | 120 s timeout, output trimmed to 8 KB, `PYTHONPATH=<project>` |
| `git_commit(message, path=".")` | `git add -A && git commit` in a workspace repo — **local** | identity from `GIT_AUTHOR_*` env; "nothing to commit" is not an error |
| `git_diff(path=".", base=None)` (step 11, Testing) | unified diff of the tree + commits against `base` (HEAD) and the untracked files | read-only, 60 KB cap, unknown base → `ToolError` |
| `git_log(path=".", n=10)` (step 11, Testing) | the last commits | read-only, n ≤ 100 |

All `path`s are relative to the workspace root; anything resolving outside it
(`..`, symlinks, absolute paths elsewhere) is rejected with a `ToolError` the model can read.
This is **not** a security sandbox — LLM-written code runs in this pod (non-root uid 999,
CPU/memory limits, timeouts). The only secret in the pod is the target repository's token (below). Fine for a local VM.

## The workspace API (step 11)

Plain Starlette routes registered with `FastMCP.custom_route` (`src/core/workspace_api.py`), so the orchestrator drives
the clones over the same Service (`toolserver.kagent.svc:3000`) the agents use for `/mcp`. The agents never see them.

| Route | Does |
|---|---|
| `GET /workspace/health` | `git ls-remote` against the target repo (`?repo=&base=` to probe another) — token mounted? reachable? how many clones |
| `GET /workspace/tasks` | the clones on the PVC |
| `POST /workspace/tasks/{id}` `{repo?, base?, depth?}` | `git clone --depth 50 --branch <base>` + `checkout -b asdlc/<id>`; re-creating replaces the clone |
| `GET /workspace/tasks/{id}` | head, branch, dirty, ahead, pushed, branch URL |
| `POST …/apply` `{files: {path: content}}` | write files into the clone and commit them (`seed: item files (n)`) — evaluation items |
| `POST …/accept` `{message, push}` | commit whatever the agents left (if anything) and, with `push`, `git push -u origin asdlc/<id>` — fast-forward only, never forced |
| `POST …/reset` `{to?}` | `git reset --hard <to or HEAD> && git clean -fd` — a rejected attempt leaves no trace |
| `POST …/pr` `{title, body, base?, draft?}` | GitHub REST: get-or-create the branch's **draft** pull request; an existing one gets the new title/body |
| `DELETE /workspace/tasks/{id}` | remove the clone (the remote branch stays) |

Errors are JSON `{"error": …}` — 400 bad input, 404 no such clone, 409 git/GitHub refused, 500 otherwise. Git runs in a
thread; one clone is never operated on concurrently (a per-task lock). Every git command has a timeout (60 s; 180 s for
clone/push).

**Credentials.** Secret `kagent/asdlc-target-repo` (`make repo-secret`, from `.env` `GITHUB_TARGET_TOKEN` +
`TARGET_REPO`) is mounted at `/etc/asdlc/github/{token,repo}` (optional: the pod starts without it). A fine-grained PAT
scoped to that one repository (Contents rw, Pull requests rw, Metadata r) is enough. The token reaches git per command
as `-c http.https://github.com/.extraheader=AUTHORIZATION: basic …` — never in a remote URL, never in `.git/config`,
never in an error message — and reaches the GitHub API as a bearer header. `TARGET_REPO` / `TARGET_BASE` env override
the file; tests use `GITHUB_TOKEN` and a `file://` bare repository as the remote.

## Layout (kmcp scaffold + our additions)

```
kmcp.yaml                 project config used by `kmcp build/deploy`
src/main.py               entrypoint (scaffold): --transport http --host --port
src/core/server.py        scaffold: FastMCP instance + auto-discovery of src/tools/*.py (+ registers the workspace routes)
src/core/workspace.py     ours: WORKSPACE root, safe_path(), bounded run_cmd()
src/core/repo.py          ours (step 11): git + GitHub plumbing — clone / apply / accept / reset / pull_request / diff / log
src/core/workspace_api.py ours (step 11): the /workspace/… routes
src/core/errors.py        ours: ToolError re-export
src/tools/<tool>.py       ours: one @mcp.tool() per file (discovered by filename)
src/seed.py               ours: seed /workspace/sample-project (the pre-step-11 shared directory; also the repo seed)
seed/sample-project/      the practice task: calc.py with 2 of 5 tests failing — pushed as `main` of the target repo
tests/                    host tests: `uv run pytest` (30 tests; test_workspace_api.py uses a local bare "GitHub")
k8s/base/mcpserver.yaml   generated by `kmcp deploy --dry-run` (make toolserver-manifest)
k8s/patch-workspace.yaml  our kustomize patch: PVC mount, the GitHub Secret mount, env, imagePullPolicy Never, limits
k8s/pvc.yaml              the workspace volume
Dockerfile                scaffold + `git` + `COPY seed/`
```

## Workflow (all from the repo root)

```
make toolserver-test        # unit tests on the host (tools + the workspace API against a local bare repo)
make toolserver-build       # kmcp build → docker image asdlc/toolserver:dev (linux/arm64)
make toolserver-load        # docker save → multipass transfer → k3s ctr import (no registry yet)
make toolserver-deploy      # kubectl apply -k toolserver/k8s ; wait for the pod
make repo-secret            # Secret asdlc-target-repo from .env + restart (step 11)
make workspace-health       # can the pod reach the target repo with its token?
make workspace-clones       # the per-task clones and their last commit
make workspace-gc HOURS=24  # remove clones of finished tasks (through the orchestrator)
make toolserver-redeploy    # after code changes: build + load + rollout restart
```

Run it locally without Kubernetes: `cd toolserver && WORKSPACE=/tmp/ws uv run python src/main.py --transport http --port 3000`
then talk to `http://localhost:3000/mcp` (e.g. `npx @modelcontextprotocol/inspector`) and `http://localhost:3000/workspace/health`.

## Adding a tool

1. `kmcp add-tool <name> --project-dir toolserver` (or copy an existing file in `src/tools/`).
2. Keep the function typed with a docstring — that *is* the schema the model sees.
3. Go through `core.workspace.safe_path()` for any path and `run_cmd()` / `core.repo.git()` for any process.
4. Add a test in `tests/test_tools.py`, then `make toolserver-redeploy` and add the name to
   `toolNames` in the agent's CRD (`agents/<agent>/agent.yaml`).
