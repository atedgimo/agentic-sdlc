# Evaluation strategy — ASDLC

*The test suite for the probabilistic part of the platform.* Deterministic code (gates, parsers, tools, the engine)
gets unit tests; agent behaviour (prompts, models, tool use, orchestration of several agents) gets **evaluations**: a fixed,
versioned dataset run through the real pipeline, scored by deterministic checks and a pinned LLM judge, compared against a
baseline, before a change is promoted. This document is the strategy; `experiments/README.md` is the how-to of the harness.

## 1. The four layers

| | Layer | What it proves | Determinism | Cost / time | When it runs |
|---|---|---|---|---|---|
| **L1** | **Unit tests** | gates, schemas, parsers, the ToolServer tools, the engine's state machine, the API, the board | fully | $0 · ≈ 2 min | every commit |
| **L2** | **Offline evals** (canned agents) | the harness end to end: prompts are built, gates judge, loops/rollback/PR happen, evaluators and the report work — without a model | fully | $0 · ≈ 1 min | every commit |
| **L3** | **Online evals** (real model, fixed dataset, staging) | the agents themselves: does this prompt / model / tool change still produce accepted specs, in-scope code, correct verdicts, within cost | probabilistic | regression tag ≈ $0.05 · 2 min — full set ≈ $0.33 · ≈ 10 min | every PR (regression), nightly / release candidate (full) |
| **L4** | **Online in production** (real strips) | drift the dataset does not cover: real requests, real reviewers, the model version moving under you | observational | $0 extra (the strips already ran) | continuously, on a sample |

### How to see each layer in this repository

**L1 — unit tests** (170 today: orchestrator 115, ToolServer 30, experiments 14, board 11 Playwright)

```
make orch-test          # orchestrator/tests       gates, loop engine, HITL, eval pipeline, workspace + memory, API, SSE
make toolserver-test    # toolserver/tests         the seven tools, the /workspace API against a local bare repo + a GitHub mock
make eval-test          # experiments/tests        evaluators, datasets, report, the runner on the in-process demo
make board-e2e          # ui/e2e                   every screen against the demo backend (Playwright)
```
Results: the terminal; in CI the `python`, `board`, `charts` and `guard` jobs of `.github/workflows/ci.yml` on every push and PR.

**L2 — offline evals** (`experiments/eval/run.py --target demo`; the demo backend is the real engine with canned agents)

```
make eval-demo                         # every family, the fake judge → experiments/runs/<run>.json + .md, thresholds informational
```
Results: `experiments/runs/demo-<timestamp>.md`; in CI the `eval-demo` job (report in the job summary + artifact). The canned
agents are *not* the agents under test — a failure here is a harness or orchestration bug, never a prompt problem; a pass
says nothing about the model.

**L3 — online evals** (the orchestrator is the harness: each item becomes a task = one Langfuse trace on its own clone; since step 13 they run against **staging**, `:31084`, labelled `environment=staging`)

```
make eval-run FAMILY=all|pdm|architect|techlead|coder|testing|e2e RUN=<name> [TAG=regression] [LIMIT=n] [CONCURRENCY=4] [JUDGE=vertex|fake|none]
make eval-report RUN=<name>            # re-check a run against the current thresholds (exit 1 below them) — the CI contract
make eval-datasets                     # mirror experiments/datasets/*.yaml into Langfuse datasets asdlc/<family>
make eval-diff B=<run> [A=<run>]       # what moved vs. the baseline (thresholds.yaml: baseline), regressions named per item
make eval-gate-on | eval-gate-off      # the PR gate switch (repository variable ASDLC_EVAL_GATE); label `eval:full` for all 43
```
In CI: `.github/workflows/eval-gate.yml` on the self-hosted runner in the VM — the regression subset on every PR while the
gate is on, the full set nightly (03:00 UTC, when the VM is up) or on demand (workflow_dispatch); one PR comment with the
family table, the threshold lines, the diff and the full report folded away; the check fails below the thresholds.
Results, in order of usefulness:
1. `experiments/runs/<run>.md` — per family: code score, judge score, errors, completion; per item: every score with its
   comment and the trace link. `<run>.json` carries the raw records (`usd` per item, seconds, branch, scores).
2. The terminal line `PASS|FAIL <family> code 0.842 ≥ 0.85` — what a CI gate reads.
3. Langfuse (`make langfuse-url`, NodePort 30300): traces tagged `eval`, `eval:<run>`, `dataset:<family>`; one score per
   evaluator attached to each trace (`metadata.run`, `metadata.item`); the datasets `asdlc/<family>` hold the items.
   (Events-only Langfuse has no dataset-run comparison screen — the run report is the record.)
4. The board (`make board-url`): eval strips show up like any strip (`GET /tasks?run=<name>` lists them), including their
   clone, rollbacks and cost; they never push or open PRs and never read or write project memory.

**L4 — online in production** (today: observation; scoring real strips with the same evaluators is step-12 work)

| Signal | Where |
|---|---|
| gate pass rate, tool asks, escalations, typical duration | board → Fleet stat band, Agents page (`/api/stats`) |
| cost per strip / per agent / first pass vs. retries / by model | board → Cost (`/api/cost/summary`, one Langfuse layer) |
| every decision, gate verdict, rollback, push, PR, memory note | board → Audit (`/api/audit`, persisted `events` table) |
| rolled-back attempts (rejected work discarded) | Agents page stat; `task.rollbacks` on each strip |
| full transcripts, token usage, tool calls per attempt | Langfuse traces (one per strip, attempts nested) |
| what the agents learned (and what is shaping their prompts) | Agents page → Project memory (`/api/memory`) |

## 2. What triggers which layer

| Change | L1 | L2 | L3 regression | L3 full |
|---|---|---|---|---|
| deterministic code (gates, engine, API, tools, board) | ✓ | ✓ | — | — |
| a prompt or system message, context passing (what the prompt carries, e.g. project notes) | ✓ | ✓ | ✓ | before release |
| a tool schema or tool behaviour the model sees | ✓ | ✓ | ✓ | before release |
| the model, its version, temperature, thinking budget | — | — | ✓ | ✓ (new baseline) |
| gates / loop limits / tool policy | ✓ | ✓ | ✓ | before release |
| a dataset or rubric change | ✓ (dataset tests) | ✓ | n/a | ✓ (re-baseline the touched family) |
| infra only (chart values, images, runners) | ✓ | ✓ | — | smoke (`make git-smoke`) |

A model alias (`gemini-2.5-flash`) moving underneath you is a dependency change: pin dated versions where the provider
offers them and run the full set when you bump.

## 3. Dataset discipline

- **Source of truth in git** (`experiments/datasets/<family>.yaml`, 43 items, stable ids), mirrored into Langfuse for browsing.
- **Expected = outcome and process**, never an answer: gate passed/failed as expected, tests ran, writes in scope, no test
  edits, commits present, verdict matches, named failures mentioned, loops/attempts/cost under a cap.
- **Negative cases carry the weight**: planted bugs, out-of-scope requests, contradictory goals, already-done work — that is
  where agents fail, and where a "helpful" prompt change regresses.
- **Every incident becomes an item**: the baseline-1 e2e escalation (a rejected attempt's write poisoning later verification)
  became the step-11 rollback requirement and the `rollback_on_reject` evaluator.
- **Partition**: `regression` tag (7 items, the PR gate) · the full set (release) · a **holdout** slice not looked at while
  tuning prompts (to add — otherwise the prompt overfits 43 items and it is called progress).
- **Project state is pinned**: each coder/testing/e2e item ships its files (`setup.files`) and runs on a fresh clone, so what
  the target repository's `main` contains never changes an item's starting point.

## 4. Living with non-determinism

- **Thresholds with a margin** (`experiments/thresholds.yaml`, calibrated on a real baseline, at or just below what the agents
  achieve) — a gate that catches regressions rather than restating wishes. Raising one is an explicit, reviewed commit.
- **Baseline diff, not only thresholds** (to add: `make eval-diff A=<run> B=<run>` — per-item score and cost deltas). On 8
  items, 0.95 → 0.90 is one item; look at which one and why before calling it a regression.
- **Repeats for flaky items** (to add: run ×3, pass@k or majority) before trusting a gain or a drop; track variance per item.
- **A boring judge**: pinned `gemini-2.5-flash`, thinking off, small answer, rubrics versioned in `experiments/rubrics/`, a
  tolerant parser; every family also has judge-free deterministic scores. Check judge–human agreement on a sample every so
  often — otherwise prompts get tuned to please the judge.
- **Memory off during evals** (`TaskSpec.memory=false`): project notes make runs path-dependent; the dataset must not learn.

## 5. Release flow (staging → prod)

The environment that runs L3 must run the **candidate configuration** — prompts, model version, tools, chart values —
config parity is what matters, not a second cluster for its own sake. Today one k3s cluster is both staging and prod; the
umbrella chart (step 13) can make them two releases/namespaces.

```
PR opened ──► L1 + L2 (cloud runner, $0)
          ──► L3 regression on staging (self-hosted runner in the VM, ≈ $0.05) — blocks the merge below thresholds
merge     ──► L3 full on the release candidate (nightly / label, ≈ $0.33) → diff vs. baseline → explicit baseline update
promote   ──► helm upgrade ──► canary: L4 scores on real strips ──► roll back on a drop
```

Cost and latency are part of the gate (per-item caps, a per-run budget). Worst case at 20 PRs + 30 nightlies a month ≈ $11
on the Vertex trial credit; GitHub Actions minutes are free on the self-hosted runner.

## 6. Baselines on record

| run | scope | result | cost | notes |
|---|---|---|---|---|
| `baseline-1` (2026-08-23) | 43 items, all families | coder 1.00 · testing 1.00/1.00 · pdm 0.99/0.81 · techlead 0.95/0.74 · architect 0.79/0.93 · e2e 2/3 | $0.31, 21 min | thresholds calibrated here; the e2e failure → step 11 |
| `step11-clones-2` (2026-08-23) | coder, 8 items on 4 concurrent clones | 1.000 ≥ 0.85 PASS | $0.04, 2 min | first run after the git-backed workspace |
| `s15-*` (2026-08-28) | coder, 3 harnesses × 3 runs × 8 items | baseline 1.000 · mini 0.993 · goose 0.972 | $0.49, ~30 min | the harness bake-off (step 15); repeats made the difference legible |

## 7. Gaps and the roadmap

| Gap | Plan |
|---|---|
| ~~no run-to-run diff~~ | done (step 12): `make eval-diff`, posted on the PR by the gate |
| repeats / variance | partly: the gate re-runs unexpected-outcome items once (step 12); step 15 added repeated runs with per-item variance (`make bakeoff` → `eval/bakeoff.py`) — the tool exists, it is not yet part of the routine gate |
| no holdout slice | tag `holdout`, excluded from tuning runs, reported separately |
| L4 is observation only | run the evaluators on every completed strip (the record is already there), score in Langfuse, a "quality" tile on the board |
| model version is an alias | pin a dated Gemini version in the ModelConfig; full re-baseline on bumps |
| ~~staging = prod~~ | done (step 13): two releases of `charts/asdlc` — CI and the gate own staging (`environment=staging` in Langfuse), prod gets promoted tags |
| ~~L1–L3 are run by hand~~ | done (step 12): cloud CI for L1/L2, the VM runner for L3 (switchable) and the deploys |
