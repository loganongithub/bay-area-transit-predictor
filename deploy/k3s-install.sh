#!/bin/bash
# Install single-node k3s on the logger instance (idempotent). Run via deploy/ssm-run.ps1.
# The logger stays on systemd; k3s only runs Postgres and the daily CronJob.
set -euo pipefail

K3S_VERSION="v1.37.2+k3s1"
ECR_CP_VERSION="v1.37.0"
ECR_CP_SHA256="dd4748d167b0167cd4a66779dbbe4964e17a29a076aaa3d2b63cfc36ae84b52c"

# 1. ECR credential provider: kubelet calls it to get a fresh ECR token (they expire every 12 h).
#    k3s looks in these two paths by default, so they must exist before k3s starts.
CP=/var/lib/rancher/credentialprovider
mkdir -p $CP/bin
if ! echo "$ECR_CP_SHA256  $CP/bin/ecr-credential-provider" | sha256sum -c --status 2>/dev/null; then
    curl -sfL -o $CP/bin/ecr-credential-provider \
        "https://artifacts.k8s.io/binaries/cloud-provider-aws/$ECR_CP_VERSION/linux/arm64/ecr-credential-provider-linux-arm64"
    echo "$ECR_CP_SHA256  $CP/bin/ecr-credential-provider" | sha256sum -c
    chmod 755 $CP/bin/ecr-credential-provider
fi
cat > $CP/config.yaml <<'EOF'
apiVersion: kubelet.config.k8s.io/v1
kind: CredentialProviderConfig
providers:
  - name: ecr-credential-provider
    matchImages: ["*.dkr.ecr.*.amazonaws.com"]
    defaultCacheDuration: "12h"
    apiVersion: credentialprovider.kubelet.k8s.io/v1
EOF

# 2. k3s config: no ingress or load balancer (nothing is served yet), kubeconfig root-only.
mkdir -p /etc/rancher/k3s
cat > /etc/rancher/k3s/config.yaml <<'EOF'
write-kubeconfig-mode: "0600"
disable:
  - traefik
  - servicelb
EOF

# 3. Install. The script verifies the k3s binary's checksum against the release.
#    SELinux is permissive on Amazon Linux 2023, and the k3s-selinux RPM has no AL2023 build.
if ! k3s --version 2>/dev/null | grep -q "${K3S_VERSION}"; then
    curl -sfL https://get.k3s.io -o /tmp/k3s-install.sh
    INSTALL_K3S_VERSION="$K3S_VERSION" INSTALL_K3S_SKIP_SELINUX_RPM=true sh /tmp/k3s-install.sh
fi

for i in $(seq 1 60); do
    k3s kubectl get nodes 2>/dev/null | grep -q ' Ready ' && break
    sleep 5
done
k3s kubectl get nodes -o wide
free -m
