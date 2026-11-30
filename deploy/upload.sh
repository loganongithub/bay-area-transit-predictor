#!/bin/bash
# Move every finished snapshot from local disk to S3, keeping the same paths.
# "mv" deletes each local file only after its upload succeeds, so a failed
# run just leaves files for the next run. Credentials come from the EC2
# instance role; no keys live on the server.
set -euo pipefail

RAW=/var/lib/transit-logger/raw
: "${S3_BUCKET:?S3_BUCKET not set in /etc/transit-logger.env}"

n=0
if [ -d "$RAW" ]; then
    n=$(find "$RAW" -type f | wc -l)
    aws s3 mv "$RAW" "s3://$S3_BUCKET/raw" --recursive --only-show-errors
fi

# Heartbeat for the "logger stopped" alarm: snapshots moved this run (0 if the logger
# is dead; no datapoint at all if this whole server is down, which also alarms).
# Never fail the upload over it.
aws cloudwatch put-metric-data --namespace Transit --metric-name SnapshotsUploaded \
    --unit Count --value "$n" --region "${AWS_DEFAULT_REGION:-us-east-2}" || true
[ -d "$RAW" ] || exit 0

# Tidy empty day folders, but only old ones so we never race the logger.
find "$RAW" -mindepth 1 -type d -empty -mmin +120 -delete
