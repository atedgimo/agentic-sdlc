# requests/ — how requirements enter the system

A **feature request** is a markdown file with YAML front-matter. It is the human-authored,
version-controlled inlet for the PDM agent (the first of the five agents):

```
---
title: Add power and sqrt            # required
project: sample-project              # workspace directory the agents work in
constraints: [no new dependencies]   # optional lists (YAML list or one item per line)
out_of_scope: [a CLI]
acceptance_hints:
  - power(2, 10) == 1024
---
Markdown body = problem, context, examples — the PDM turns it into a spec.
```

Submit one with `make feature FILE=requests/add-power-and-sqrt.md` (→ `POST /features/markdown`),
or use the form in the orchestrator UI (http://<vm-ip>:30084/), or `POST /features` with JSON.
The request is stored with the task; the PDM also saves a copy at `docs/requests/<task-id>.md`
in the workspace for provenance. GitHub issues/webhooks arrive with the CI/CD step.
