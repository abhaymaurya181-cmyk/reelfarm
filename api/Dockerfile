FROM python:3.12-slim-trixie
RUN pip install --no-cache-dir --retries 10 --timeout 60 uv==0.13.15
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_HTTP_TIMEOUT=120 UV_HTTP_RETRIES=10
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY alembic.ini ./
COPY migrations/ migrations/
COPY reelfarm_api/ reelfarm_api/
ENV PATH=/app/.venv/bin:$PATH
RUN useradd --create-home --uid 10001 api
USER 10001
EXPOSE 8000
CMD ["uvicorn", "reelfarm_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
