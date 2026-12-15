# One image for the render-time model (ADR 0011): the MLflow server, the
# training Job and the predictor service. Same base as the API.
FROM python:3.12-slim-trixie
RUN pip install --no-cache-dir --retries 10 --timeout 60 uv==0.13.15
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_HTTP_TIMEOUT=120 UV_HTTP_RETRIES=10
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY reelfarm_ml/ reelfarm_ml/
ENV PATH=/app/.venv/bin:$PATH MLFLOW_DISABLE_AGENT_HINT=1 MLFLOW_DISABLE_TELEMETRY=true \
    DO_NOT_TRACK=true GIT_PYTHON_REFRESH=quiet HOME=/tmp
RUN useradd --uid 10001 ml
USER 10001
