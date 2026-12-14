from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # CloudNativePG gives a plain postgresql:// URI; we switch it to the async driver.
    database_url: str = "postgresql://app:app@localhost:5432/app"
    nats_url: str = "nats://localhost:4222"
    max_frames_per_job: int = 1000

    @property
    def async_database_url(self) -> str:
        url = self.database_url
        for prefix in ("postgresql://", "postgres://"):
            if url.startswith(prefix):
                return "postgresql+asyncpg://" + url[len(prefix):]
        return url


settings = Settings()
