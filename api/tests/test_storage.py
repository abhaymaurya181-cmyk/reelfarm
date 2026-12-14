import io

from reelfarm_api import storage


class FakeS3:
    def __init__(self):
        self.calls = []

    def get_object(self, Bucket, Key):
        self.calls.append((Bucket, Key))
        return {"Body": io.BytesIO(b"png")}


class FakeBlob:
    def __init__(self, calls, bucket, key):
        self.calls, self.bucket, self.key = calls, bucket, key

    def download_as_bytes(self):
        self.calls.append((self.bucket, self.key))
        return b"png"


class FakeGCS:
    def __init__(self):
        self.calls = []

    def bucket(self, name):
        calls = self.calls
        return type("B", (), {"blob": lambda _self, key: FakeBlob(calls, name, key)})()


def test_read_frame_splits_bucket_from_output_key_s3(monkeypatch):
    # The worker stores output_key as "<bucket>/<key>" (Phase 2), not the bare key.
    fake = FakeS3()
    monkeypatch.setenv("STORAGE_BACKEND", "s3")
    monkeypatch.setattr(storage, "_s3", lambda: fake)
    assert storage.read_frame("frames/jobs/abc/frame_0001.png") == b"png"
    assert fake.calls == [("frames", "jobs/abc/frame_0001.png")]


def test_read_frame_gcs(monkeypatch):
    fake = FakeGCS()
    monkeypatch.setenv("STORAGE_BACKEND", "gcs")
    monkeypatch.setattr(storage, "_gcs", lambda: fake)
    assert storage.read_frame("rf-frames/jobs/abc/frame_0001.png") == b"png"
    assert fake.calls == [("rf-frames", "jobs/abc/frame_0001.png")]


def test_scene_features_read_next_to_the_scene(monkeypatch):
    class S3:
        calls = []

        def get_object(self, Bucket, Key):
            self.calls.append((Bucket, Key))
            return {"Body": io.BytesIO(b'{"complexity": 3, "triangles": 51200}')}

    fake = S3()
    monkeypatch.setenv("STORAGE_BACKEND", "s3")
    monkeypatch.setattr(storage, "_s3", lambda: fake)
    assert storage.scene_features("demo-c3.blend") == {"complexity": 3, "triangles": 51200}
    assert fake.calls == [(storage.SCENES_BUCKET, "demo-c3.json")]


def test_scene_without_features_still_renders(monkeypatch):
    class Missing:
        def get_object(self, Bucket, Key):
            raise KeyError("NoSuchKey")

    monkeypatch.setenv("STORAGE_BACKEND", "s3")
    monkeypatch.setattr(storage, "_s3", lambda: Missing())
    assert storage.scene_features("old.blend") is None
