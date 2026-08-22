# ASDLC strip board — the live UI (step 7)

An air-traffic-control **strip board** for the orchestrator: one strip per task, one bay per agent
(PDM → Architect → Tech lead → Coder ⟲ Testing), a **holding pattern** between Coder and Testing that
shows the loop (`attempt n/N`), a persistent **Clearance** rail for human decisions, a live status line
and a cost ticker in the header. Everything on the page changes over **SSE** — no polling, no reload.

```
┌ ASDLC STRIP BOARD  ● live   9089ce · coder · write_file sample-project/calc.py            $0.09 today ┐
├───────────────────────────────────────────────────────────────────────┬───────────────────────────────┤
│ PDM      ARCHITECT   TECH LEAD   CODER   (⟲ attempt 2/4 ⟲)  TESTING  │ CLEARANCE                     │
│ passed   passed      passed      hold                       failed   │ WAITING AFTER IMPLEMENT       │
│ STRIPS · 9089ce feature … hold · a1ae3b code … done                   │ what happened · why it paused │
│ STRIP 9089CE — attempts: # step agent item gate tools s trace         │ failed attempts (1)           │
│                                                                       │ [Approve] [Request changes]   │
│                                                                       │ [Reject task]                 │
└───────────────────────────────────────────────────────────────────────┴───────────────────────────────┘
```

## How it is wired

| Piece | Where | Notes |
|---|---|---|
| Event stream | `GET /api/events` → [`src/lib/sse.ts`](src/lib/sse.ts) | `snapshot` (all tasks) then `task` / `status` frames with ids. The browser reconnects by itself with `Last-Event-ID` (server replays from a 500-event ring buffer, `retry: 1000`); if it gives up, the hook reopens with exponential backoff 1 → 30 s. Badge: live / reconnecting / offline. |
| Board state | [`src/lib/model.ts`](src/lib/model.ts) | Per-bay state from a task (`idle · running · passed · failed · awaiting · escalated`), the holding-pattern counter (`loops + 1` / `max_loops + 1`), trace URLs. |
| Decisions | `POST /api/tasks/{id}/decision` | **Approve** → `approve`, **Request changes** → `changes` (note required, the stage re-runs with it), **Reject task** → `cancel`; escalated strips get **Retry** (`retry`, optional note) and Reject. |
| Cost ticker | `GET /api/cost?since=<local midnight>` | The orchestrator asks Langfuse's metrics API for `sum(totalCost)` — Langfuse's own cost data, no ledger of our own; 30 s cache, refreshed every 30 s. |
| Trace links | `attempt.trace_url` / `GET /api/config` | `http://<langfuse>/project/asdlc/traces/<trace_id>` — the trace is the log viewer. |
| Status line | `status` SSE events | Emitted by the engine at attempt start, per tool call while the agent works (non-blocking A2A send + `tasks/get` polling), on gate results, loops, escalation, pauses and decisions. |
| Inlet | `POST /api/features` | "File a feature request" — the same FeatureRequest as `make feature FILE=…`. |

`/api/…` is the only origin the page talks to: Vite proxies it in development, nginx in the cluster
([`nginx.conf.template`](nginx.conf.template): `proxy_buffering off`, 1 h read timeout — SSE needs both).

## Run it

```bash
make board-install                       # npm ci + Playwright's Chromium (once)
make board-demo                          # terminal 1: demo backend on :8080 (real engine, canned agents, no cluster)
make board-dev                           # terminal 2: http://127.0.0.1:5173 with /api → :8080
make board-dev-cluster                   # …or /api → the cluster's orchestrator (NodePort 30084)
make board-e2e                           # Playwright against the demo backend (headless)
make board-build board-load board-deploy # image → k3s → http://<vm-ip>:30086
make board-smoke                         # one live run on the deployed board (≈ $0.02): PDM → approve → Architect
```

Demo backend knobs: `DEMO_DELAY` (seconds per tool call), `DEMO_TESTING_FAIL_FIRST=1` (the first verify fails once →
the holding pattern), `SSE_DROP_EVERY=N` (the server closes every stream after N events → exercises reconnect).

## What the browser tests prove ([`e2e/board.spec.ts`](e2e/board.spec.ts))

1. Filing a feature makes a strip appear and the bays move `working → hold → passed` **without a reload** (the page
   navigates exactly once); tool-level status lines (`pdm · write_file …`) arrive over SSE.
2. The Clearance rail: **Approve** advances, **Request changes** needs a note and re-runs the stage with it,
   **Reject task** ends the strip (`stopped`).
3. The holding pattern reads `attempt 1/4` on the first pass and `attempt 2/4` after Testing sends the item back.
4. With `SSE_DROP_EVERY=8` the server keeps closing the stream; the badge reports reconnects and the board still ends in
   the exact state the server holds (replay from `Last-Event-ID`).
5. The cost ticker renders the backend's value; every bay's "View trace" points at `…/project/asdlc/traces/<id>`.

## Design notes

- **Direction**: a controller's flight-progress strip board. Strips are the tasks, bays are the agents, a clearance is a
  human hand-off, the holding pattern is the Coder ⟲ Testing loop. Every structural device encodes something true
  about the pipeline — nothing is decorative.
- **Tokens** ([`src/index.css`](src/index.css)): board `#E6E3DA`, ink `#1B1F24`, rule `#2A2E33`, signal `#1F57A6`;
  strips idle `#F7F5EE` · working `#F1DC84` · passed `#CFE3CF` · failed `#EFB3A8` · clearance `#BBD3EA`. 2 px radius,
  thick ink rules instead of cards and shadows.
- **Type**: IBM Plex Sans Condensed (bay labels, panel titles — uppercase, tracked), IBM Plex Mono (ids, the status
  line, strip printing), IBM Plex Sans (body). Self-hosted through `@fontsource` — the board works offline inside the VM.
- **Motion**: a 6 s sweep on the working bay/strip, the marker orbiting the holding pattern (4 s), a 400 ms fade on
  the status line. `prefers-reduced-motion` switches all of it off (the marker then sits still at the top of the track).
- **Copy**: sentence case, plain verbs; the buttons say what they do and the rail says why the pipeline paused.
- shadcn/ui (base-nova style on Base UI): `Button`, `Textarea`, `ScrollArea`; the rest is plain markup on the tokens.

Out of scope for now: authentication, multi-user, mobile layout, editing artifacts in place.
