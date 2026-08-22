#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# image-load.sh — put a locally built image into the k3s node (no registry yet).
#
#   IMAGE=asdlc/toolserver:dev   infra/scripts/image-load.sh     (make toolserver-load)
#   IMAGE=asdlc/orchestrator:dev infra/scripts/image-load.sh     (make orch-load)
#
#   docker save  →  multipass transfer  →  sudo k3s ctr images import
#
# Manifests use imagePullPolicy: Never, so the node must hold the image; re-run
# after every build. A registry replaces this in the CI/CD step.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need docker; need multipass
require_vm
[ -n "${IMAGE:-}" ] || die "IMAGE=<name:tag> is required (e.g. IMAGE=asdlc/orchestrator:dev)"
TAR="${TMPDIR:-/tmp}/$(echo "$IMAGE" | tr '/:' '__').tar"

docker image inspect "$IMAGE" >/dev/null 2>&1 || die "image '$IMAGE' not found locally — build it first"
log "Saving $IMAGE → $TAR"
docker save "$IMAGE" -o "$TAR"
ok "$(du -h "$TAR" | cut -f1) tarball"

log "Transferring to VM '$VM_NAME'"
multipass transfer "$TAR" "$VM_NAME:/tmp/image.tar"

log "Importing into k3s containerd"
vm_exec sudo k3s ctr images import /tmp/image.tar | grep -E 'unpacking|done' || true
vm_exec rm -f /tmp/image.tar
rm -f "$TAR"
ok "node now has: $(vm_exec sudo k3s ctr images ls -q | grep "${IMAGE#*/}" | head -1)"
