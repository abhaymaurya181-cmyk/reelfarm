"""Prometheus metrics for a worker, served on :9000/metrics.

The `node` and `pod` labels are added by the PodMonitor from Kubernetes, not here.
"""

from prometheus_client import Counter, Gauge, Histogram, start_http_server

PORT = 9000

FRAMES = Counter("reelfarm_worker_frames_total", "Frames this worker finished", ["status"])  # done|failed
RENDER_SECONDS = Histogram(
    "reelfarm_worker_render_seconds", "Wall time to render and upload one frame",
    buckets=(2, 5, 10, 15, 20, 30, 45, 60, 90, 120, 300),
)
CPU_SECONDS = Counter("reelfarm_worker_cpu_seconds_total", "Blender CPU seconds used on frames")
BUSY = Gauge("reelfarm_worker_busy", "1 while rendering a frame, 0 while waiting for work")


def serve() -> None:
    start_http_server(PORT)  # a small background thread
