#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# toolserver-load.sh — put a locally built image into the k3s node (no registry).
#
#   IMAGE   image:tag to load (default asdlc/toolserver:dev)
#
#   docker save  →  multipass transfer  →  sudo k3s ctr images import
#
# The MCPServer manifest uses imagePullPolicy: Never, so the node must hold the
# image. Re-run after every `make toolserver-build`. A registry replaces this in
# the CI/CD step.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need docker; need multipass
require_vm
IMAGE="${IMAGE:-asdlc/toolserver:dev}"
TAR="${TMPDIR:-/tmp}/$(echo "$IMAGE" | tr '/:' '__').tar"

docker image inspect "$IMAGE" >/dev/null 2>&1 || die "image '$IMAGE' not found locally — run 'make toolserver-build'"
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
