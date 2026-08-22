# experiments — Langfuse around the agents

Step 3: `trace_coder.py` sends one task to the Coder agent over A2A and records the whole loop
in the self-hosted Langfuse as one trace (`@observe()` root, a generation per model turn with
token usage, a tool observation per tool call). The agent pod additionally exports its own
OpenTelemetry spans to the same project (`make langfuse-otel`), so one run can be compared
outside-in vs inside-out.

```
make trace-test                                       # from the repo root
cd experiments && uv run pytest                       # offline tests on tests/fixtures/a2a_task.json
uv run python trace_coder.py --fixture tests/fixtures/a2a_task.json   # replay without calling the agent
```

Env: `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` (read from the repo `.env`), `LANGFUSE_BASE_URL`
(`http://<vm-ip>:30300`), `KAGENT_A2A_URL` (`http://<vm-ip>:30083/api/a2a/kagent/coder/`).
