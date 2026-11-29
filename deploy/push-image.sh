#!/bin/bash
# Build the pipeline image for the server (arm64) and push it to ECR, tagged with the git commit.
#   bash deploy/push-image.sh        (from Git Bash, repo root, after `aws login`)
# Tags are immutable in ECR, so commit first: a dirty tree is refused.
set -euo pipefail
REG=088668667830.dkr.ecr.us-east-2.amazonaws.com
REPO=transit-pipeline
[ -z "$(git status --porcelain -- groundtruth scoring pipeline db tools logger docker requirements-pipeline.txt)" ] \
    || { echo "commit your changes first (the image tag is the commit)"; exit 1; }
TAG=$(git rev-parse --short HEAD)

# Windows only: Docker falls back to the wincred helper, which can't store ECR's long
# token ("The stub received bad data"). Log in with a throwaway config and the helpers
# off PATH; the token is deleted right after the push.
DOCKER=docker
CFG=$(mktemp -d); trap 'rm -rf "$CFG"' EXIT
echo '{"auths":{}}' > "$CFG/config.json"
if command -v cygpath >/dev/null; then
    DOCKER="/c/Program Files/Docker/Docker/resources/bin/docker.exe"
    PATH="$(echo "$PATH" | tr ':' '\n' | grep -vi docker | paste -sd:)"
    CFG_ARG="$(cygpath -w "$CFG")"
else
    CFG_ARG="$CFG"
fi
aws ecr get-login-password --region us-east-2 | "$DOCKER" --config "$CFG_ARG" login --username AWS --password-stdin $REG
# --provenance=false: one plain manifest, so ECR's lifecycle rule sees one image per tag.
"$DOCKER" --config "$CFG_ARG" buildx build --platform linux/arm64 --provenance=false \
    -f docker/pipeline.Dockerfile --build-arg CODE_VERSION=$TAG -t $REG/$REPO:$TAG --push .
echo "pushed $REG/$REPO:$TAG"
