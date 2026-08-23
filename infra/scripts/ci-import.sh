#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# ci-import.sh — put IMAGE (built with docker) into the k3s node's containerd.
#   inside the VM (the self-hosted runner: RUNNER_IN_VM=1 or k3s on PATH):  docker save | sudo k3s ctr -n k8s.io images import -
#   from the Mac:                                                              infra/scripts/image-load.sh (save → transfer → import)
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
[ -n "${IMAGE:-}" ] || die "IMAGE=<name:tag> is required"
if [ -n "${RUNNER_IN_VM:-}" ] || command -v k3s >/dev/null 2>&1; then
  need docker
  docker image inspect "$IMAGE" >/dev/null 2>&1 || die "image '$IMAGE' not found locally — build it first (make ci-build)"
  docker save "$IMAGE" | sudo k3s ctr -n k8s.io images import - | grep -E 'unpacking|done' || true
  ok "node now has: $(sudo k3s ctr -n k8s.io images ls -q | grep -F "${IMAGE#*/}" | head -1)"
else
  IMAGE="$IMAGE" exec "$(dirname "$0")/image-load.sh"
fi
