#!/bin/bash
# Apply the transit k8s manifests on the server. deploy/k8s-deploy.ps1 ships the
# manifests to /tmp/transit-k8s and sets IMAGE before running this.
set -euo pipefail
: "${IMAGE:?set IMAGE to the ECR pipeline image}"
K="k3s kubectl"
DIR=/tmp/transit-k8s

$K apply -f $DIR/namespace.yaml

# DB Secret from SSM Parameter Store. Values go through root-only files, not the
# command line (which other processes can read), and are never printed.
if ! $K -n transit get secret transit-db >/dev/null 2>&1; then
    S=$(mktemp -d /run/transit-db.XXXX); trap 'rm -rf "$S"' EXIT
    aws ssm get-parameter --region us-east-2 --name /transit-logger/db-password \
        --with-decryption --query Parameter.Value --output text > "$S/password"
    printf 'postgresql://transit:%s@postgres:5432/transit' "$(cat "$S/password")" > "$S/url"
    $K -n transit create secret generic transit-db --from-file=password="$S/password" --from-file=url="$S/url"
fi

$K apply -f $DIR/postgres.yaml
sed "s|IMAGE_PIPELINE|$IMAGE|" $DIR/pipeline-cronjob.yaml | $K apply -f -
$K -n transit rollout status statefulset/postgres --timeout=180s
$K -n transit get pods,cronjobs
rm -rf $DIR
