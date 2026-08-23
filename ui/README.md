# ASDLC board v2 — the orchestrator's seven screens (step 9)

Built from the design handoff (`UI mockups for agentic-sdlc.zip`, seven screens `1a`–`1g`) in the **Nocturne** skin the
prototype was drawn in: dark ground `#161826`, surface `#232532`, text `#e9e9ed`, accent `#9184d9` with a neutral and an
accent ramp, one desaturated red for failed / escalated, Inter for text and IBM Plex Mono for ids, tool calls and status
lines, 8 px cards, outlined buttons. Every screen is downstream of the same live stream (`GET /api/events`, SSE) and the
same decision endpoint; nothing polls the task list.

| Route | Screen | What it shows |
|---|---|---|
| `/` | **Fleet** (1a) | stat band (`/api/stats`), one row per strip with a pill per pipeline step (`⟲ n/max` while looping, `step · hold`, `step ✗ n/max`), per-strip cost (`/api/cost/strips`), the Clearance rail (one card per waiting or escalated strip, Approve / Request changes / Reject / Open triage) and the status stream |
| `/file` | **File a request** (1b) | the `FeatureRequest` form with chip groups, a `feature` / `code` switch, "What will run" built from `/api/config` pipelines, a comparable-cost card from `/api/cost/summary` + `/api/stats` |
| `/clearance/:id` | **Approval gate** (1c) | artifact tabs (spec · adr · plan · evidence) from the task record, plan tasks flagged when their files are outside the ADR's `files_touched`, the gate's structured checks, the decision history, a note (required for changes), "Approve — <what happens next>" / "Request changes — re-run <step>" / "Reject task"; a paused tool call shows the step-8 tool ask in the same pane; the top bar links the strip's branch and draft PR (step 11) |
| `/triage/:id` | **Failure triage** (1d) | the attempts of the exhausted loop side by side, the pattern sentence, the pytest output and `feedback_for_coder`, the escalation note, what changed each attempt (diffstat), "Where to send it back to" radios (Coder · Tech lead · Architect · PDM, built from the pipeline), "Retry from <agent> with this note" (`retry` + `from_step`), "Reset the loop counter only", "Reject task" |
| `/agents` | **Agents & tools** (1e) | the five Agent CRDs read from the cluster (model, tools, `requireApproval`, readiness), calls per tool today from Langfuse, the permission-model paragraph, stat cards (rolled-back attempts since step 11), and the **project memory** panel — the notes every prompt carries, add / retire (`/api/memory`); "cluster view unavailable" outside the cluster |
| `/cost` | **Cost & tokens** (1f) | Today / 7 days / 30 days, KPIs, by agent first pass vs retries, most expensive strips, daily bars, by model — all from `/api/cost/summary`, which reads Langfuse's metrics on **one** instrumentation layer |
| `/audit` | **Audit** (1g) | the persisted event log (`/api/audit`): decisions, gates, escalations, tool calls; search, filter chips, rows you caused highlighted, Load earlier, Export JSON |
| `/strips/:id?` | **Strips** | the step-7 single-strip board (bays, holding pattern, attempts table, rail) inside the shell |

## How it is wired

- `src/lib/store.tsx` — one provider: the event stream (`useEventStream`: `snapshot` · `task` · `status` · `event` frames, `Last-Event-ID` replay, backoff 1 → 30 s, the live / reconnecting / offline badge in every top bar), `/api/config`, the cost ticker.
- `src/lib/model.ts` — everything derived from a task: `pills()` per pipeline step, `deriveStages` / `loopInfo` for the strip board, `liveDetail`, `attemptCost` (a strip's Langfuse cost split by token share — the same rule the backend uses), formatters.
- `src/lib/api.ts` — `/api/...` only (Vite proxies it in development, nginx in the cluster).
- `src/components/shell/` — sidebar (172 px), top bar (46 px), Nocturne primitives (`Btn`, `Tag`, `Card`, `Stat`, `Section`).
- `src/components/{fleet,request,gate,…}` and `src/pages/*` — one folder per screen; `src/components/{Board,Bay,HoldingPattern,…}` are the step-7 board, re-skinned through the tokens.
- Tokens live in `src/index.css` (`@theme inline`); the old board names (`--color-strip-*`, `--color-rule`, …) are mapped onto Nocturne so the strip view keeps working.

## Run it

```bash
make board-install                       # npm ci + Playwright's Chromium (once)
make board-demo                          # terminal 1: demo backend on :8080 (real engine, canned agents, no cluster)
make board-dev                           # terminal 2: http://127.0.0.1:5173 with /api → :8080
make board-dev-cluster                   # …or /api → the cluster's orchestrator (NodePort 30084)
make board-e2e                           # Playwright, every screen, against the demo backend
make board-build board-load board-deploy # image → k3s → http://<vm-ip>:30086
make board-smoke                         # one live run on the cluster (≈ $0.02)
```

Demo knobs: `DEMO_DELAY` (seconds per tool call), `DEMO_TESTING_FAIL_FIRST=1` (the first verify of a work item fails →
the holding pattern), `DEMO_TOOL_APPROVAL=1` (the Coder pauses before `git_commit`), `SSE_DROP_EVERY=N` (the server
closes every stream after N events → reconnect), `DEMO_COST` / `DEMO_CLUSTER` (synthetic cost figures and cluster view).

## What the browser tests prove (`e2e/`)

- `fleet.spec.ts` — a feature filed from the form appears as a row and moves `working → hold → passed` over SSE with
  exactly two document loads; the rail's Approve and Reject work; the stream survives the server closing it and a reload.
- `clearance.spec.ts` — tabs, gate checks, history, note-required Request changes, Approve through spec → design → plan
  (the plan's scope-drift flag), and a tool ask rejected with a reason from the gate page.
- `triage.spec.ts` — an escalated strip: the attempt band, the pattern sentence, evidence, diffstats, retry from the
  Architect with a note (`from_step`), the strip re-runs from design.
- `pages.spec.ts` — Agents (cluster view, `requireApproval` chip), Cost (KPIs, range switch), Audit (filters, search,
  export link), Strips.

## Design notes

- Layout, density, hierarchy and copy follow the handoff exactly (sidebar 172 px, top bar 46 px, fleet grid
  `78px 1fr 360px 92px 76px`, rail 274 px, decision pane 380 px, triage pane 392 px, request panel 330 px).
- Icons are lucide where the handoff wanted Phosphor glyphs; the text glyphs `✓ ✗ ⟲ ↗` stay inside mono pills as drawn.
- Motion: the working row / bay sweep (6 s), the orbiting holding-pattern marker (4 s), the status line fade (400 ms) —
  all off under `prefers-reduced-motion`. Focus is a 2 px accent ring at 2 px offset.
- Desktop only (≥ 1240 px), as in the handoff.

Step 11 added `GitLinks` (branch ↗ / PR #n ↗ on Clearance, Triage and Strips), `asdlc/<id> · PR #n` in the fleet row and the
strip header, and the Agents page's memory panel; the demo backend's `FakeWorkspace` makes the links render without GitHub.
