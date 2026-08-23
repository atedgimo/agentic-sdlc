#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# runner-install.sh — step 12: a GitHub Actions self-hosted runner INSIDE the Multipass VM, as a systemd service.
#
# GitHub's cloud runners cannot reach the k3s cluster in the VM, so the eval gate (real agents) and the deploy job run on
# this runner. It gets, inside the VM as user `ubuntu`:
#   docker-ce (arm64 image builds), helm, uv, gh, jq, make · ~/.kube/config from /etc/rancher/k3s/k3s.yaml
#   ~/actions-runner/ = the latest actions-runner (linux-arm64), registered to GITHUB_REPO with labels `asdlc-vm`,
#   installed with `svc.sh` (survives reboots), and a `.env` of NON-secret settings the workflows read
#   (KUBECONFIG, KUBE_CONTEXT=default, VM_IP, TARGET_REPO, VERTEX_LOCATION, RUNNER_IN_VM=1).
# Secrets never go through here: the jobs read Langfuse / Vertex credentials from the cluster at run time
# (infra/scripts/cluster-creds.sh). The registration token comes from `gh api` on the Mac, is piped to the VM on stdin,
# expires in an hour and is never printed.
#
#   CONFIRM=yes   required (installs packages in the VM, registers a runner on GitHub)
#   GITHUB_REPO   owner/name (default: the origin remote)
#   RUNNER_NAME   default asdlc-vm · RUNNER_LABELS default asdlc-vm
# Idempotent: re-running upgrades the tools, re-registers the runner (--replace) and restarts the service.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need gh; need jq; need multipass
require_vm
GITHUB_REPO="${GITHUB_REPO:-$(git -C "$REPO_ROOT" remote get-url origin | sed -E 's#.*github.com[:/]##; s#\.git$##')}"
RUNNER_NAME="${RUNNER_NAME:-asdlc-vm}"
RUNNER_LABELS="${RUNNER_LABELS:-asdlc-vm}"
: "${TARGET_REPO:=atedgimo/asdlc-sample-calc}"
: "${VERTEX_LOCATION:=us-central1}"
[ "${CONFIRM:-}" = "yes" ] || die "this installs docker/helm/uv/gh in VM '$VM_NAME' and registers runner '$RUNNER_NAME' on $GITHUB_REPO — re-run with CONFIRM=yes"
gh auth status >/dev/null 2>&1 || die "gh is not logged in — run: gh auth login"

log "Registration token for $GITHUB_REPO (valid 1 h, not shown)"
token="$(gh api -X POST "repos/$GITHUB_REPO/actions/runners/registration-token" --jq .token)"
[ -n "$token" ] || die "could not get a registration token (does the gh login have admin on $GITHUB_REPO?)"

log "Installing tools + the runner inside VM '$VM_NAME' (several minutes the first time; output is the VM's)"
script="$(cat <<'EOS'
set -euo pipefail
read -r TOKEN
export DEBIAN_FRONTEND=noninteractive
echo "==> apt: ca-certificates curl jq git make"
sudo apt-get update -qq && sudo apt-get install -y -qq ca-certificates curl jq git make >/dev/null
if ! command -v docker >/dev/null; then
  echo "==> docker-ce"; curl -fsSL https://get.docker.com | sudo sh >/dev/null; sudo usermod -aG docker "$USER"
fi
if ! command -v helm >/dev/null; then
  echo "==> helm"; curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash >/dev/null
fi
if ! [ -x "$HOME/.local/bin/uv" ]; then
  echo "==> uv"; curl -LsSf https://astral.sh/uv/install.sh | sh >/dev/null 2>&1
fi
if ! command -v gh >/dev/null; then
  echo "==> gh"
  sudo mkdir -p -m 755 /etc/apt/keyrings
  curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg | sudo tee /etc/apt/keyrings/githubcli-archive-keyring.gpg >/dev/null
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" | sudo tee /etc/apt/sources.list.d/github-cli.list >/dev/null
  sudo apt-get update -qq && sudo apt-get install -y -qq gh >/dev/null
fi
echo "==> kubeconfig for $USER"
mkdir -p "$HOME/.kube" && sudo cp /etc/rancher/k3s/k3s.yaml "$HOME/.kube/config" && sudo chown "$USER" "$HOME/.kube/config" && chmod 600 "$HOME/.kube/config"
VM_IP="$(hostname -I | awk '{print $1}')"
echo "==> actions-runner"
ver="$(curl -s https://api.github.com/repos/actions/runner/releases/latest | jq -r .tag_name | tr -d v)"
mkdir -p "$HOME/actions-runner" && cd "$HOME/actions-runner"
if [ -f svc.sh ] && [ -f .runner ]; then
  sudo ./svc.sh stop >/dev/null 2>&1 || true
  ./config.sh remove --token "$TOKEN" >/dev/null 2>&1 || true
fi
if ! [ -f "./bin/Runner.Listener" ] || ! grep -q "\"$ver\"" ./bin/Runner.Listener.deps.json 2>/dev/null; then
  curl -sL "https://github.com/actions/runner/releases/download/v$ver/actions-runner-linux-arm64-$ver.tar.gz" | tar xz
fi
./config.sh --url "https://github.com/$GITHUB_REPO" --token "$TOKEN" --name "$RUNNER_NAME" --labels "$RUNNER_LABELS" --unattended --replace >/dev/null
cat > .env <<EOF
KUBECONFIG=$HOME/.kube/config
KUBE_CONTEXT=default
RUNNER_IN_VM=1
VM_IP=$VM_IP
TARGET_REPO=$TARGET_REPO
VERTEX_LOCATION=$VERTEX_LOCATION
ORCH_URL=http://$VM_IP:30084
EOF
echo "$PATH:$HOME/.local/bin:/usr/local/bin" > .path
sudo ./svc.sh install "$USER" >/dev/null 2>&1 || true
sudo ./svc.sh start >/dev/null
sleep 3
sudo ./svc.sh status | tail -3
echo "runner $RUNNER_NAME v$ver: docker $(docker --version 2>/dev/null | cut -d, -f1 | awk '{print $3}'), helm $(helm version --short 2>/dev/null), uv $("$HOME/.local/bin/uv" --version | awk '{print $2}'), gh $(gh --version | head -1 | awk '{print $3}')"
EOS
)"
# the token travels on stdin (read -r TOKEN), never as an argument
VM_EXEC_TIMEOUT=1500 _mp_exec env GITHUB_REPO="$GITHUB_REPO" RUNNER_NAME="$RUNNER_NAME" RUNNER_LABELS="$RUNNER_LABELS" \
  TARGET_REPO="$TARGET_REPO" VERTEX_LOCATION="$VERTEX_LOCATION" bash -c "$script" <<<"$token"
ok "runner installed in the VM"
log "GitHub's view"
gh api "repos/$GITHUB_REPO/actions/runners" --jq '.runners[] | "  \(.name)  \(.status)\(if .busy then " (busy)" else "" end)  labels: \([.labels[].name] | join(","))"'
