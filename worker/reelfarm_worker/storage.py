"""Object storage behind one small interface, two backends.

STORAGE_BACKEND=s3  (default, kind): SeaweedFS through boto3. Reads S3_ENDPOINT,
                    AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY.
STORAGE_BACKEND=gcs (GKE): Google Cloud Storage. No keys at all: the pod's
                    Kubernetes ServiceAccount is mapped to a Google identity
                    (Workload Identity) and the client finds it by itself.

Bucket names come from SCENES_BUCKET / FRAMES_BUCKET (GCS names are global, so
they differ per project).
"""

import os
from pathlib import Path
from typing import Protocol

SCENES_BUCKET = os.environ.get("SCENES_BUCKET", "scenes")
FRAMES_BUCKET = os.environ.get("FRAMES_BUCKET", "frames")


class Store(Protocol):
    def download(self, bucket: str, key: str, path: Path) -> None: ...
    def upload(self, path: Path, bucket: str, key: str, content_type: str) -> None: ...
    def put_bytes(self, bucket: str, key: str, data: bytes, content_type: str) -> None: ...


class S3Store:
    def __init__(self):
        import boto3
        from boto3.s3.transfer import TransferConfig
        from botocore.config import Config

        self.s3 = boto3.client(
            "s3",
            endpoint_url=os.environ["S3_ENDPOINT"],
            region_name=os.environ.get("AWS_REGION", "us-east-1"),
            # SeaweedFS (like MinIO) wants bucket names in the path, not the hostname.
            config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 5, "mode": "standard"}),
        )
        # No transfer thread pool: our files are ~1 MB, and boto3's pool threads
        # lose the trace context, so their S3 spans would drop out of the trace.
        self.no_threads = TransferConfig(use_threads=False)

    def download(self, bucket, key, path):
        self.s3.download_file(bucket, key, str(path), Config=self.no_threads)

    def upload(self, path, bucket, key, content_type):
        self.s3.upload_file(str(path), bucket, key, ExtraArgs={"ContentType": content_type},
                            Config=self.no_threads)

    def put_bytes(self, bucket, key, data, content_type):
        self.s3.put_object(Bucket=bucket, Key=key, Body=data, ContentType=content_type)


class GCSStore:
    def __init__(self):
        from google.cloud import storage as gcs

        self.client = gcs.Client()  # credentials from Workload Identity (metadata server)

    def download(self, bucket, key, path):
        self.client.bucket(bucket).blob(key).download_to_filename(str(path))

    def upload(self, path, bucket, key, content_type):
        self.client.bucket(bucket).blob(key).upload_from_filename(str(path), content_type=content_type)

    def put_bytes(self, bucket, key, data, content_type):
        self.client.bucket(bucket).blob(key).upload_from_string(data, content_type=content_type)


def client() -> Store:
    backend = os.environ.get("STORAGE_BACKEND", "s3")
    if backend == "gcs":
        return GCSStore()
    if backend == "s3":
        return S3Store()
    raise ValueError(f"unknown STORAGE_BACKEND {backend!r} (use s3 or gcs)")
