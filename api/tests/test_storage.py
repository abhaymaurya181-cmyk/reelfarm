import io

from reelfarm_api import storage


class FakeS3:
    def __init__(self):
        self.calls = []

    def get_object(self, Bucket, Key):
        self.calls.append((Bucket, Key))
        return {"Body": io.BytesIO(b"png")}


def test_read_frame_splits_bucket_from_output_key(monkeypatch):
    # The worker stores output_key as "<bucket>/<key>" (Phase 2), not the bare key.
    fake = FakeS3()
    monkeypatch.setattr(storage, "client", lambda: fake)
    assert storage.read_frame("frames/jobs/abc/frame_0001.png") == b"png"
    assert fake.calls == [("frames", "jobs/abc/frame_0001.png")]
