"""Download one day's archived snapshots (and the static schedules) from S3.

The cloud version of tools/sync.ps1, used by the daily job so it can run
anywhere with S3 read access (a container, a k8s CronJob), not just a laptop
with the AWS CLI. Files already present with the same size are skipped, so a
rerun only fetches what's missing.

Credentials come from the usual AWS chain: an instance/pod role in the cloud,
or your `aws login` session locally.
"""

import os

DEFAULT_FEEDS = ("act_vehicles", "act_tripupdates")


def _download_prefix(s3, bucket, prefix, dest_dir):
    n_new = n_total = 0
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            rel = obj["Key"][len(prefix):]
            if not rel or rel.endswith("/"):
                continue
            dest = os.path.join(dest_dir, *rel.split("/"))
            n_total += 1
            if os.path.exists(dest) and os.path.getsize(dest) == obj["Size"]:
                continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            tmp = dest + ".part"
            s3.download_file(bucket, obj["Key"], tmp)
            os.replace(tmp, dest)   # never leave a half-written file under the real name
            n_new += 1
    return n_new, n_total


def fetch_day(day, bucket, raw_dir, feeds=DEFAULT_FEEDS, region=None, s3=None):
    """raw_dir/<feed>/<day>/... for each feed, plus raw_dir/static/act/... ; returns {prefix: (new, total)}."""
    if s3 is None:
        import boto3
        s3 = boto3.client("s3", region_name=region)
    out = {}
    for feed in feeds:
        prefix = "raw/%s/%s/" % (feed, day)
        out[prefix] = _download_prefix(s3, bucket, prefix, os.path.join(raw_dir, feed, day))
        if out[prefix][1] == 0:
            raise FileNotFoundError("nothing in s3://%s/%s" % (bucket, prefix))
    prefix = "raw/static/act/"
    out[prefix] = _download_prefix(s3, bucket, prefix, os.path.join(raw_dir, "static", "act"))
    return out
