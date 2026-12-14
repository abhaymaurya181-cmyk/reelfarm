from reelfarm_api.events import next_frame_status as nxt


def test_normal_path():
    assert nxt("queued", "started", False) == "rendering"
    assert nxt("rendering", "done", False) == "done"


def test_done_is_terminal():
    # A redelivered frame can send "started" after another worker finished it.
    assert nxt("done", "started", False) == "done"
    assert nxt("done", "failed", True) == "done"


def test_retryable_failure_goes_back_to_queued():
    assert nxt("rendering", "failed", False) == "queued"


def test_final_failure():
    assert nxt("rendering", "failed", True) == "failed"
    assert nxt("failed", "started", False) == "failed"


def test_late_success_after_failure_wins():
    assert nxt("failed", "done", False) == "done"


def test_stale_failure_does_not_requeue_newer_attempt():
    # Attempt 1 died; attempt 2 is rendering; attempt 1's late failure arrives.
    assert nxt("rendering", "failed", False, stale=True) == "rendering"


def test_stale_start_is_ignored():
    assert nxt("queued", "started", False, stale=True) == "queued"


def test_stale_done_still_counts():
    # An older attempt finishing is a real result.
    assert nxt("rendering", "done", False, stale=True) == "done"
