# agents/ — moved (step 13)

The five pipeline agents (PDM, Architect, Tech Lead, Coder, Testing) are rendered by the umbrella chart, once per
environment:

- prompts (system messages): `charts/asdlc/files/agents/<name>.md`
- tools, `requireApproval`, model, description: `agents:` in `charts/asdlc/values.yaml`
- apply: `make asdlc-deploy ENV=staging|prod` (CI deploys staging on every push to main)

The `hello` smoke agent (step 1) still lives in `infra/k8s-manifests/agent-hello.yaml`, namespace `kagent`.
