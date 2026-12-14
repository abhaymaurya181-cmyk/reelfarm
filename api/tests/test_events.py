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
