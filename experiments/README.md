# experiments — evaluation (step 10) and the Langfuse tracing spike (step 3)

## Evaluation harness (step 10)

The strategy — the four layers (unit · offline · online on staging · online in production), what triggers which, dataset
discipline, non-determinism, the release flow — is in [docs/evaluation-strategy.md](../docs/evaluation-strategy.md). This
section is the how-to.

Three dataset families, as the brief asks: **per-agent** (`pdm`, `architect`, `techlead`, `coder`, `testing`), **end-to-end**
(`e2e`), and **regression** items inside them (tagged `regression` — every real incident of steps 6–9 became one).
The items are YAML in [`datasets/`](datasets/) (the source of truth, reviewed with the code) and are mirrored into Langfuse
datasets `asdlc/<family>` by `make eval-datasets`, so items, the trace of each run and the scores can be browsed there.

```
make eval-install                      # uv sync (langfuse, pyyaml, google-genai, the orchestrator as an editable dependency)
make eval-test                         # unit tests + the runner against the in-process demo backend
make eval-demo [FAMILY=…] [LIMIT=n]    # the whole harness for free: demo backend + fake judge → runs/<run>.json + .md
make eval-datasets                     # YAML → Langfuse datasets (create-or-update by item id)
make eval-run FAMILY=testing RUN=t-1   # one family on the cluster (≈ $0.10); FAMILY=all ≈ $1; TAG=regression; LIMIT=n; JUDGE=fake|none
make eval-report [RUN=…]               # print a run's table; exit 1 below the thresholds (the CI gate's contract, step 12)
make eval-diff B=<run> [A=<run>]       # what moved vs. the baseline (thresholds.yaml: baseline): families, items, regressions (step 12)
```

**How a run works** (`eval/run.py`): each item becomes an orchestrator task — one Langfuse trace tagged `eval`,
`eval:<run>`, `dataset:<family>`. Per-agent items use the new **eval pipeline** (`TaskSpec.eval = {step, artifacts,
work_item, …}`): the declared step is cloned with the same prompt, gate and artifact path, approvals off, gated tools
auto-approved, no loop — one attempt whose record carries the gate checks, artifact, verdict, pytest evidence, writes,
diffstat, commits and usage. End-to-end items run `POST /features?auto_approve=true&unattended=true`. Coder / Testing /
e2e items first seed the project state they need (`setup.files`) through the ToolServer pod (`seed.py --force --apply -`),
one at a time — the workspace is shared. Then the evaluators score the record; scores go to the item's trace in Langfuse
(best-effort) and to `runs/<run>.json` + `.md`, the record of truth.

**Evaluators** ([`eval/evaluators.py`](eval/evaluators.py)) are code first: `completed`, `gate_passed` (the engine's own
gate), `criteria_min`, `must_mention` / `must_not_promise`, `interfaces_min`, `options_min`, `files_touched_include`,
`decision_mentions`, `max_tasks`, `criteria_per_task_min`, `files_within_adr`, `pytest_pass`, `writes_within_scope`,
`no_test_edits`, `commits_min`, `verdict_matches`, `failure_mentions`, `no_scope_false_positive`, `attempts_max`,
`loops_max`, `cost_max_usd` (Langfuse per-trace cost). The **judge** ([`eval/judge.py`](eval/judge.py)) is
`gemini-2.5-flash` on Vertex with the project's service-account key, one call per judged item, rubrics in
[`rubrics/`](rubrics/) (`spec_intent`, `adr_justified`, `plan_bounded`, `feedback_actionable`), strict JSON
`{"score": 0..1, "reason"}`; `FakeJudge` on the demo target. Item score = mean of its evaluators; family score = mean
over items; [`thresholds.yaml`](thresholds.yaml) decides PASS/FAIL per family (code, judge, completed).

**Langfuse v4 events-only:** datasets and items work; *dataset runs* and the scores *read* API do not, so the SDK's
`run_experiment` is not used and the run report is ours. The CI gate (step 12) reads `runs/<run>.json`, not
`langfuse/experiment-action`.

Item shapes, per family:

| family | input | expected |
|---|---|---|
| pdm | the `FeatureRequest` | `criteria_min`, `must_mention`, `must_not_promise` (+ judge `spec_intent`) |
| architect | `{spec}` | `interfaces_min`, `options_min`, `files_touched_include`, `decision_mentions` (+ `adr_justified`) |
| techlead | `{spec, adr}` | `max_tasks`, `files_within_adr`, `criteria_per_task_min` (+ `plan_bounded`) |
| coder | `{work_item, files_allowed}` + `setup.files` | `pytest_pass`, `writes_within_scope`, `no_test_edits`, `commits_min` |
| testing | `{work_item}` + `setup.files` (clean or a planted bug) | `verdict`, `failure_mentions`, `no_scope_false_positive` (+ `feedback_actionable`) |
| e2e | `{request, max_loops}` + `setup` | `completed`, `attempts_max`, `loops_max`, `rollback_on_reject`, `cost_max_usd` |

Since step 11 every item runs on its **own clone** of the target repository: `setup.files` travel in the task spec
(`setup`, clone-relative; the old `sample-project/` prefix is tolerated) and land as one commit before the step runs — no
kubectl, no shared-workspace lock, items of every family run concurrently (`--concurrency`). Evaluation tasks are
`git: local` (nothing is pushed, no PR) and `memory: false` (the project notes neither shape nor learn from them).

## Tracing spike (step 3)

`trace_coder.py` sends one task to the Coder agent over A2A and records the whole loop in the self-hosted Langfuse as
one trace (`@observe()` root, a generation per model turn with token usage, a tool observation per tool call).

```
make trace-test                                       # from the repo root
uv run pytest                                         # offline tests on tests/fixtures/a2a_task.json
uv run python trace_coder.py --fixture tests/fixtures/a2a_task.json   # replay without calling the agent
```

Env: `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` (read from the repo `.env`), `LANGFUSE_BASE_URL`
(`http://<vm-ip>:30300`), `KAGENT_A2A_URL` (`http://<vm-ip>:30083/api/a2a/kagent/coder/`); for the cluster eval target also
`ORCH_URL` and `VERTEX_PROJECT` / `VERTEX_LOCATION` / `VERTEX_SA_KEY_FILE` (the judge).
