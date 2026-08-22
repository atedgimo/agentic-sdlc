# ASDLC infrastructure — step 1

Local Kubernetes for the agentic-SDLC project: a Multipass VM running **k3s + Cilium**, with
**kagent** installed via Helm, one `ModelConfig` and one smoke-test `Agent`.
Everything is driven by the root [`Makefile`](../Makefile) — run `make help`.

```
┌─ macOS host (thin clients only) ───────────────────────────────────────┐
│  make · multipass · kubectl · helm · jq · kagent CLI                  │
│  ~/.kube/config  ──context "asdlc"──┐                                  │
└─────────────────────────────────────┼──────────────────────────────────┘
                                      ▼   https://<vm-ip>:6443
┌─ Multipass VM "asdlc" (Ubuntu 24.04, 4 CPU / 12 GiB / 40 GiB) ──────────┐
│  k3s (server)  ─ CNI: Cilium (eBPF)  ─ traefik · coredns · metrics     │
│  namespace kagent:  controller · ui · kmcp                              │
│     Secret kagent-gemini  ◄── ModelConfig gemini-flash ◄── Agent hello │
└────────────────────────────────────────────────────────────────────────┘
```

Everything stateful (cluster, pods, Secrets) lives **inside the VM**. The host only gets
CLIs and one kubeconfig context.

## Prerequisites (host)

| Tool | Install | Notes |
|---|---|---|
| Multipass | `brew install --cask multipass` | VM manager (QEMU on Apple Silicon) |
| kubectl, helm, jq | `brew install kubectl helm jq` | thin clients |
| kagent CLI | `make kagent-cli` | `brew install kagent` |
| GNU make | built-in (3.81 is fine) | |
| Google AI Studio key | <https://aistudio.google.com/apikey> | free tier; goes in `.env` |

Host sizing: the VM takes up to 12 GiB RAM while running (k3s+Cilium+kagent idle ≈ 3 GiB).
If you also run OrbStack/Docker Desktop Kubernetes, stop it first.

## Quick start

```bash
cp .env.example .env          # fill GOOGLE_API_KEY (and optionally OPENROUTER_API_KEY)
make up                       # ≈ 5–10 min on first run (image pulls)
```

`make up` runs, in order — each target is idempotent and can be run alone:

| Target | What it does |
|---|---|
| `check-tools` | verifies host CLIs + `.env` keys (warns, doesn't fail, on missing keys) |
| `vm-create` | `multipass launch 24.04 --cpus 4 --memory 12G --disk 40G`; starts the VM if it exists |
| `k3s-install` | k3s with `--flannel-backend=none --disable-network-policy --disable-kube-proxy`, Cilium CLI, `cilium install 1.20.1` (kube-proxy replacement), waits for node Ready |
| `kubeconfig` | copies the VM kubeconfig, rewrites IP + names → context `asdlc`, backs up and merges `~/.kube/config` |
| `kagent-cli` | `brew install kagent` |
| `kagent-install` | namespace, Secrets from `.env`, `helm upgrade --install` `kagent-crds` + `kagent` with [`kagent/values.yaml`](kagent/values.yaml) |
| `apply` | `kubectl apply -f infra/k8s-manifests/` → `ModelConfig gemini-flash`, `Agent hello`, UI NodePort |
| `smoke-test` | `kagent invoke --agent hello` — **step 1 is done when this prints an answer** |

Daily use: `make down` (stop VM, keep state) · `make vm-create` (resume) · `make kagent-status` ·
`make ui-url` (kagent UI) · `make vm-shell` (kubectl/cilium inside the VM).

### kagent UI

The UI is reachable directly from the Mac at **`http://<vm-ip>:30082`** (`make ui-url` prints it) via the
NodePort Service in [`k8s-manifests/ui-nodeport.yaml`](k8s-manifests/ui-nodeport.yaml) — no port-forward,
survives restarts. If the VM IP changes, the port stays the same. Alternative: `make dashboard`
(port-forward to <http://localhost:8082>, runs until Ctrl-C).

## Configuration

Every knob is a Make variable (`make VM_MEM=16G vm-create`) or, for secrets, a line in `.env`:

| Variable | Default | Purpose |
|---|---|---|
| `VM_NAME` / `VM_CPUS` / `VM_MEM` / `VM_DISK` / `VM_IMAGE` | `asdlc` / 4 / 12G / 40G / 24.04 | Multipass VM |
| `K3S_VERSION` | *(latest)* | pin e.g. `v1.33.3+k3s1` |
| `CILIUM_VERSION` | `1.20.1` | Cilium CNI |
| `KAGENT_VERSION` | `0.9.12` | kagent Helm chart version (empty = latest) |
| `KUBE_CONTEXT` | `asdlc` | name in `~/.kube/config` |
| `NS` | `kagent` | namespace |
| `.env: GOOGLE_API_KEY` | — | Gemini free tier (default model) |
| `.env: OPENROUTER_API_KEY` | — | optional, `make apply-openrouter` |
| `.env: ANTHROPIC_API_KEY` | — | later; Secret is created automatically when set |

Models are declared in YAML, not variables — that's the point of `ModelConfig`:

- [`k8s-manifests/modelconfig-gemini.yaml`](k8s-manifests/modelconfig-gemini.yaml) — `gemini-3.6-flash` (free)
- [`k8s-manifests/optional/modelconfig-openrouter.yaml`](k8s-manifests/optional/modelconfig-openrouter.yaml) — an OpenRouter `:free` model via `provider: OpenAI` + `openAI.baseUrl`
- to move to Claude later: add a `ModelConfig` with `provider: Anthropic`, `apiKeySecret: kagent-anthropic`, and point the Agent's `modelConfig` at it. Nothing else changes.

## Layout

```
Makefile                      targets + docs (make help)
.env.example                  secrets template → copy to .env
infra/
  README.md                   this file
  scripts/
    lib.sh                    shared helpers, loads .env, defaults
    check-tools.sh            host prerequisites
    vm-create.sh              multipass launch / start
    k3s-install.sh            k3s + Cilium inside the VM
    kubeconfig.sh             host access (backup + merge ~/.kube/config)
    kagent-install.sh         Secrets + Helm install
    smoke-test.sh             one agent call
  kagent/values.yaml          Helm values
  k8s-manifests/              ModelConfig + Agent CRDs (applied by `make apply`)
    optional/                 OpenRouter variants (`make apply-openrouter`)
```

## Troubleshooting

**VM IP changed after a restart** → `make kubeconfig` rewrites the context. If kubectl then fails
with a TLS/SAN error, add the new IP to the server cert:
`multipass exec asdlc -- sudo sh -c 'echo "tls-san: [<new-ip>]" >> /etc/rancher/k3s/config.yaml && systemctl restart k3s'`, then `make kubeconfig` again.

**A target looks stuck** → nothing here waits forever: VM boot ≤ 2 min, `cilium status --wait` ≤ 5 min,
`kubectl wait` ≤ 3 min, Helm ≤ 10 min — each fails loudly on timeout. What takes time on a first run:
k3s binary download (~1 min), Cilium image pulls (~1–2 min), kagent image pulls (~2–3 min). To see
progress while keeping a record: `make k3s-install 2>&1 | tee /tmp/k3s-install.log`. If you Ctrl-C a
run, just re-run the same target — every step checks what already exists and skips it.

**Rebuilding: node shows Ready but Cilium pods are missing** → a stale `/etc/cni/net.d/05-cilium.conflist`
from the previous install fooled the kubelet. `make k3s-uninstall` removes it now; after an uninstall,
`multipass restart asdlc` gives the cleanest slate before `make k3s-install`.

**`make k3s-install` right after `multipass restart`** → scripts wait up to 2 min for the VM to be
reachable over SSH; "VM is Restarting" is normal for the first ~30 s.

**Scripting `multipass exec` yourself** → two rules, both learned the hard way (see `infra/scripts/lib.sh`):
never redirect the *host* side of `multipass exec` to `/dev/null` (it hangs forever — silence inside the
guest instead, `vm_quiet`), and give every call a hard cap (`VM_EXEC_TIMEOUT`, default 600 s, via `perl alarm`
because macOS has no `timeout`). Don't `kubectl wait … pod --all` in kube-system either: the k3s Helm-install
Job pods finish as `Completed` and never become Ready.

**Node NotReady right after `k3s-install`** → expected until Cilium is up; the script waits on
`cilium status --wait`. Check with `make cluster-status` or `make vm-shell` → `cilium status`.

**Helm 4 and OCI charts** → the host has Helm 4.x. If `kagent-install` fails on the OCI pull,
fall back to the CLI installer inside the same cluster: `kagent install --profile minimal`.

**`ModelConfig` shows an error / agent never answers** → usually the Secret: `.env` key missing
or `make kagent-install` not re-run after adding it. `kubectl -n kagent describe modelconfig gemini-flash`.

**Gemini free-tier rate limits** → 429s under load; limits are per key and visible in AI Studio.
For an agent loop, the OpenRouter `ModelConfig` is a second free pool.

**Reset everything** → `make nuke` (asks for confirmation) then `make up`.

## Baseline (first successful smoke test, 2026-08-22)

```
$ make smoke-test
==> Agent status
modelconfig.kagent.dev/gemini-flash   Gemini   gemini-3.6-flash
agent.kagent.dev/hello                Declarative   python   READY=True   ACCEPTED=True
==> Waiting for agent Deployment 'hello' (≤ 3 min)
deployment "hello" successfully rolled out
==> Port-forwarding kagent-controller → localhost:8083 (temporary)
==> Invoking 'hello': What is 2+2? Answer in one sentence.

  task state : completed
  agent reply: Two plus two equals four.

==> VM memory headroom
               total   used   free   available
Mem:            11Gi   4.1Gi  345Mi  7.6Gi
  ✔ smoke test PASSED — step 1 exit criterion met
```

Versions that produced it: Ubuntu 24.04.4 (arm64) · k3s v1.36.3+k3s1 · Cilium 1.20.1 (CLI 0.19.7) ·
kagent chart 0.9.12 · Helm 4.2.3 on the host · model `gemini-3.6-flash`
(`gemini-2.5-flash` is refused for new API users as of this date — keep the model in the `ModelConfig`).
