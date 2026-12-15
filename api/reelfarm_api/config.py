from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # CloudNativePG gives a plain postgresql:// URI; we switch it to the async driver.
    database_url: str = "postgresql://app:app@localhost:5432/app"
    nats_url: str = "nats://localhost:4222"
    max_frames_per_job: int = 1000
    # Render-time estimates (ML-3). Empty predictor_url turns them off.
    predictor_url: str = "http://predictor:8080"
    predictor_timeout: float = 3.0  # predictor shares the CPU with renders
    max_workers: int = 6            # KEDA maxReplicaCount (worker/scaledobject.yaml)
    worker_cpu_request: float = 2   # worker/worker.yaml requests: what a frame pays for
    worker_memory_gb: float = 1
    startup_seconds: float = 10     # scale from zero: first frame starts after ~10 s

    @property
    def async_database_url(self) -> str:
        url = self.database_url
        for prefix in ("postgresql://", "postgres://"):
            if url.startswith(prefix):
                return "postgresql+asyncpg://" + url[len(prefix):]
        return url


settings = Settings()
