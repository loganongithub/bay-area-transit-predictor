#!/bin/bash
# Add a 2 GB swap file (idempotent). Only the nightly scoring job should touch it.
set -euo pipefail
if ! swapon --show | grep -q /swapfile; then
    [ -f /swapfile ] || { dd if=/dev/zero of=/swapfile bs=1M count=2048 status=none; chmod 600 /swapfile; mkswap /swapfile; }
    swapon /swapfile
fi
grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
# Prefer dropping file cache over swapping out running processes.
echo 'vm.swappiness=10' > /etc/sysctl.d/90-swap.conf
sysctl -q -p /etc/sysctl.d/90-swap.conf
free -m
