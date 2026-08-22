#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# vm-create.sh — create the Multipass VM that hosts the whole cluster.
#
# Idempotent:
#   * VM missing  → `multipass launch` with VM_IMAGE / VM_CPUS / VM_MEM / VM_DISK
#   * VM stopped  → start it
#   * VM running  → nothing
# Then prints the guest's resources and IP so you can eyeball them.
# -----------------------------------------------------------------------------
. "$(dirname "$0")/lib.sh"
need multipass; need jq

if vm_exists; then
  state="$(vm_state)"
  ok "VM '$VM_NAME' already exists (state: $state)"
  if [ "$state" != "Running" ]; then
    log "Starting '$VM_NAME'"
    multipass start "$VM_NAME"
  fi
else
  log "Launching '$VM_NAME': Ubuntu $VM_IMAGE, $VM_CPUS CPU, $VM_MEM RAM, $VM_DISK disk"
  multipass launch "$VM_IMAGE" --name "$VM_NAME" --cpus "$VM_CPUS" --memory "$VM_MEM" --disk "$VM_DISK"
fi

log "Guest resources"
multipass exec "$VM_NAME" -- bash -s <<'EOF'
. /etc/os-release
echo "  os:    $PRETTY_NAME ($(uname -m))"
echo "  cpus:  $(nproc)"
echo "  mem:   $(free -h | awk '/^Mem/{print $2}')"
echo "  disk:  $(df -h / | awk 'NR==2{print $2" total, "$4" free"}')"
EOF
ok "IP: $(vm_ip)"
