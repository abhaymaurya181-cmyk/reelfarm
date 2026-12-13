"""S3 access. Works with SeaweedFS locally and any S3-compatible store later.

Reads S3_ENDPOINT, AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY from the environment.
"""

import os

import boto3
from botocore.config import Config

SCENES_BUCKET = os.environ.get("SCENES_BUCKET", "scenes")
FRAMES_BUCKET = os.environ.get("FRAMES_BUCKET", "frames")


def client():
    return boto3.client(
        "s3",
        endpoint_url=os.environ["S3_ENDPOINT"],
        region_name=os.environ.get("AWS_REGION", "us-east-1"),
        # SeaweedFS (like MinIO) wants bucket names in the path, not the hostname.
        config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 5, "mode": "standard"}),
    )
