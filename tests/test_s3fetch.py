import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pipeline import s3fetch  # noqa: E402


class FakeS3:
    """Just enough of boto3's S3 client: a paginator and download_file."""

    def __init__(self, objects):
        self.objects = objects          # {key: bytes}
        self.downloads = []

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        s3 = self

        class P:
            def paginate(self, Bucket, Prefix):
                keys = sorted(k for k in s3.objects if k.startswith(Prefix))
                yield {"Contents": [{"Key": k, "Size": len(s3.objects[k])} for k in keys[:2]]}
                if keys[2:]:
                    yield {"Contents": [{"Key": k, "Size": len(s3.objects[k])} for k in keys[2:]]}
        return P()

    def download_file(self, bucket, key, dest):
        self.downloads.append(key)
        with open(dest, "wb") as f:
            f.write(self.objects[key])


OBJECTS = {
    "raw/act_vehicles/2026-11-27/a.pb.gz": b"1",
    "raw/act_vehicles/2026-11-27/b.pb.gz": b"22",
    "raw/act_vehicles/2026-11-27/c.pb.gz": b"333",
    "raw/act_tripupdates/2026-11-27/d.pb.gz": b"4",
    "raw/act_tripupdates/2026-11-28/e.pb.gz": b"5",       # other day: not fetched
    "raw/static/act/2026-11-27/act_x.zip": b"zip",
}


def test_fetches_day_and_static(tmp_path):
    s3 = FakeS3(OBJECTS)
    out = s3fetch.fetch_day("2026-11-27", "b", str(tmp_path), s3=s3)
    assert out["raw/act_vehicles/2026-11-27/"] == (3, 3)      # across two pages
    assert (tmp_path / "act_vehicles" / "2026-11-27" / "c.pb.gz").read_bytes() == b"333"
    assert (tmp_path / "static" / "act" / "2026-11-27" / "act_x.zip").exists()
    assert not (tmp_path / "act_tripupdates" / "2026-11-28").exists()
    assert not list(tmp_path.rglob("*.part"))


def test_rerun_skips_existing(tmp_path):
    s3fetch.fetch_day("2026-11-27", "b", str(tmp_path), s3=FakeS3(OBJECTS))
    s3 = FakeS3(OBJECTS)
    out = s3fetch.fetch_day("2026-11-27", "b", str(tmp_path), s3=s3)
    assert s3.downloads == [] and out["raw/act_vehicles/2026-11-27/"] == (0, 3)


def test_missing_day_fails_loudly(tmp_path):
    with pytest.raises(FileNotFoundError):
        s3fetch.fetch_day("2026-12-25", "b", str(tmp_path), s3=FakeS3(OBJECTS))
