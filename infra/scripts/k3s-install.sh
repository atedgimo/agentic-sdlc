#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# k3s-install.sh — install k3s + Cilium inside the VM.
#
# Why these flags:
#   --flannel-backend=none --disable-network-policy   k3s ships Flannel; we
#                                                      replace it with Cilium
#   --disable-kube-proxy                               Cilium's eBPF kube-proxy
#                                                      replacement handles Services
#   --write-kubeconfig-mode 644                        lets the non-root guest
#                                                      user run kubectl/cilium
#   --tls-san <VM IP>                                  the host talks to the
#                                                      API server by VM IP
#
# Steps (each skipped if already done):
#   1. k3s server             → node stays NotReady until a CNI exists
#   2. Cilium CLI (arm64/amd64 auto-detected) — docs.cilium.io/en/stable/installation/k3s
#   3. cilium install <CILIUM_VERSION> with k3s' default pod CIDR 10.42.0.0/16
#   4. wait for Cilium + node Ready
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need multipass; need jq
require_vm
VM_IP="$(vm_ip)"

# ---- 1. k3s -----------------------------------------------------------------
if vm_quiet test -x /usr/local/bin/k3s; then
  ok "k3s already installed: $(vm_exec k3s --version | head -1)"
else
  log "Installing k3s${K3S_VERSION:+ $K3S_VERSION} (Flannel disabled — Cilium will be the CNI)"
  vm_script INSTALL_K3S_VERSION="$K3S_VERSION" VM_IP="$VM_IP" <<'EOF'
set -euo pipefail
curl -sfL https://get.k3s.io | INSTALL_K3S_EXEC="--flannel-backend=none --disable-network-policy --disable-kube-proxy --write-kubeconfig-mode 644 --tls-san ${VM_IP}" sh -
# convenience for `make vm-shell`
grep -q 'KUBECONFIG=/etc/rancher/k3s' ~/.bashrc || echo 'export KUBECONFIG=/etc/rancher/k3s/k3s.yaml' >> ~/.bashrc
EOF
  ok "k3s installed: $(vm_exec k3s --version | head -1)"
fi

# ---- 2. Cilium CLI -----------------------------------------------------------
if vm_quiet test -x /usr/local/bin/cilium; then
  ok "cilium CLI already installed: $(vm_exec cilium version --client 2>/dev/null | head -1)"
else
  log "Installing Cilium CLI"
  vm_script <<'EOF'
set -euo pipefail
CILIUM_CLI_VERSION=$(curl -s https://raw.githubusercontent.com/cilium/cilium-cli/main/stable.txt)
CLI_ARCH=amd64; [ "$(uname -m)" = "aarch64" ] && CLI_ARCH=arm64
cd /tmp
curl -L --fail --remote-name-all "https://github.com/cilium/cilium-cli/releases/download/${CILIUM_CLI_VERSION}/cilium-linux-${CLI_ARCH}.tar.gz"{,.sha256sum}
sha256sum --check "cilium-linux-${CLI_ARCH}.tar.gz.sha256sum"
sudo tar xzvfC "cilium-linux-${CLI_ARCH}.tar.gz" /usr/local/bin >/dev/null
rm -f "cilium-linux-${CLI_ARCH}.tar.gz"{,.sha256sum}
EOF
  ok "cilium CLI installed: $(vm_exec cilium version --client 2>/dev/null | head -1)"
fi

# ---- 3. Cilium CNI -----------------------------------------------------------
# `cilium install` records a Helm release; its DaemonSet is the cheapest "is it installed" probe.
if vm_quiet env KUBECONFIG=/etc/rancher/k3s/k3s.yaml kubectl -n kube-system get daemonset cilium; then
  ok "Cilium already installed (DaemonSet present) — skipping install"
else
  log "Installing Cilium $CILIUM_VERSION (pod CIDR 10.42.0.0/16)"
  vm_script CILIUM_VERSION="$CILIUM_VERSION" VM_IP="$VM_IP" <<'EOF'
set -euo pipefail
cilium install --version "$CILIUM_VERSION" \
  --set ipam.operator.clusterPoolIPv4PodCIDRList="10.42.0.0/16" \
  --set kubeProxyReplacement=true \
  --set k8sServiceHost="$VM_IP" --set k8sServicePort=6443
EOF
fi

# ---- 4. Wait ------------------------------------------------------------------
log "Waiting for Cilium and the node to become Ready"
vm_script <<'EOF'
set -euo pipefail
cilium status --wait --wait-duration 5m --interactive=false
kubectl wait --for=condition=Ready node --all --timeout=180s
# Wait on workloads, not on `pod --all`: k3s' helm-install Job pods end as Completed and
# would never satisfy a Ready condition.
kubectl -n kube-system rollout status ds/cilium        --timeout=180s
kubectl -n kube-system rollout status ds/cilium-envoy  --timeout=180s
kubectl -n kube-system rollout status deploy/coredns   --timeout=180s
echo
kubectl get nodes -o wide
kubectl -n kube-system get pods
EOF
ok "cluster is up inside '$VM_NAME' ($VM_IP) — next: make kubeconfig"
