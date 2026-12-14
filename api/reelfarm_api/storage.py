"""Read-only object storage for the UI: list scenes, fetch rendered frames.

The browser never talks to storage: the API streams the bytes. Two backends,
picked by STORAGE_BACKEND (same as the worker):
  s3  (default, kind): SeaweedFS via boto3; S3_ENDPOINT + AWS_* keys.
  gcs (GKE): Google Cloud Storage via Workload Identity; no keys.
"""

import json
import os
from functools import cache

SCENES_BUCKET = os.environ.get("SCENES_BUCKET", "scenes")


@cache
def _s3():
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url=os.environ["S3_ENDPOINT"],
        region_name=os.environ.get("AWS_REGION", "us-east-1"),
        config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 3, "mode": "standard"}),
    )


@cache
def _gcs():
    from google.cloud import storage as gcs

    return gcs.Client()


def backend() -> str:
    return os.environ.get("STORAGE_BACKEND", "s3")


def list_scenes() -> list[dict]:
    if backend() == "gcs":
        blobs = _gcs().list_blobs(SCENES_BUCKET)
        items = [{"key": b.name, "size": b.size or 0} for b in blobs]
    else:
        out = _s3().list_objects_v2(Bucket=SCENES_BUCKET)
        items = [{"key": o["Key"], "size": o["Size"]} for o in out.get("Contents", [])]
    return [i for i in items if i["key"].endswith(".blend")]


def scene_features(scene_key: str) -> dict | None:
    """The facts generate.py wrote next to the scene ("x.blend" -> "x.json").
    None for scenes made before features existed, or uploaded by hand."""
    key = scene_key.removesuffix(".blend") + ".json"
    try:
        if backend() == "gcs":
            data = _gcs().bucket(SCENES_BUCKET).blob(key).download_as_bytes()
        else:
            data = _s3().get_object(Bucket=SCENES_BUCKET, Key=key)["Body"].read()
        return json.loads(data)
    except Exception:  # missing, unreadable: the job still renders, just without features
        return None


def read_frame(output_key: str) -> bytes:
    """`output_key` is what the worker stores: "<bucket>/<key>"."""
    bucket, _, key = output_key.partition("/")
    if backend() == "gcs":
        return _gcs().bucket(bucket).blob(key).download_as_bytes()
    return _s3().get_object(Bucket=bucket, Key=key)["Body"].read()
