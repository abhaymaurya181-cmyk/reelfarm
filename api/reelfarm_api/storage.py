"""Read-only S3 access for the UI: list scenes, fetch rendered frames.

The browser never talks to S3 (SeaweedFS is not exposed). The API streams the
bytes, so S3 keys stay inside the cluster. Reads S3_ENDPOINT,
AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY from the environment.
"""

import os
from functools import cache

import boto3
from botocore.config import Config

SCENES_BUCKET = os.environ.get("SCENES_BUCKET", "scenes")
FRAMES_BUCKET = os.environ.get("FRAMES_BUCKET", "frames")


@cache
def client():
    return boto3.client(
        "s3",
        endpoint_url=os.environ["S3_ENDPOINT"],
        region_name=os.environ.get("AWS_REGION", "us-east-1"),
        config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 3, "mode": "standard"}),
    )


def list_scenes() -> list[dict]:
    out = client().list_objects_v2(Bucket=SCENES_BUCKET)
    return [{"key": o["Key"], "size": o["Size"]} for o in out.get("Contents", [])
            if o["Key"].endswith(".blend")]


def read_frame(output_key: str) -> bytes:
    """`output_key` is what the worker stores: "<bucket>/<key>"."""
    bucket, _, key = output_key.partition("/")
    return client().get_object(Bucket=bucket, Key=key)["Body"].read()
