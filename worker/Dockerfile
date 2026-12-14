# ReelFarm render worker: official Blender build + a small Python wrapper.
# Stage 1 downloads Blender and checks its published SHA-256.
FROM python:3.12-slim-trixie AS blender
ARG BLENDER_VERSION=5.3.1
ARG BLENDER_SHA256=32949925325bb85ee4273ea4c05841aa7abad81c5549c1543409f6824bc182fe
RUN apt-get update && apt-get install -y --no-install-recommends curl xz-utils ca-certificates \
 && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL -o /tmp/blender.tar.xz \
      "https://download.blender.org/release/Blender${BLENDER_VERSION%.*}/blender-${BLENDER_VERSION}-linux-x64.tar.xz" \
 && echo "${BLENDER_SHA256}  /tmp/blender.tar.xz" | sha256sum -c - \
 && mkdir /opt/blender \
 && tar -xJf /tmp/blender.tar.xz -C /opt/blender --strip-components=1 \
 && rm /tmp/blender.tar.xz

# Stage 2: runtime. Only the shared libraries headless Blender links against
# (found with `ldd /opt/blender/blender`).
# libGL.so.1 must exist, but `blender -b` never opens a GL context. So we take
# only the small libglvnd loader packages, not the Mesa drivers + LLVM that
# `apt install libgl1` pulls in (~150 MB we never use).
FROM python:3.12-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends \
      libx11-6 libxext6 libxi6 libxfixes3 libxrender1 libxkbcommon0 libsm6 libice6 \
 && cd /tmp && apt-get download libgl1 libglvnd0 libglx0 \
 && for deb in /tmp/*.deb; do dpkg-deb -x "$deb" /; done && ldconfig \
 && rm -rf /tmp/*.deb /var/lib/apt/lists/*
COPY --from=blender /opt/blender /opt/blender
ENV PATH=/opt/blender:$PATH
RUN blender --version | head -1 && ! ldd /opt/blender/blender | grep "not found"

RUN pip install --no-cache-dir --retries 10 --timeout 60 uv==0.13.15
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_HTTP_TIMEOUT=120 UV_HTTP_RETRIES=10
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
ENV PATH=/app/.venv/bin:$PATH
COPY scenes/ scenes/
COPY reelfarm_worker/ reelfarm_worker/

RUN useradd --create-home --uid 10001 worker
USER 10001
ENTRYPOINT ["python", "-m", "reelfarm_worker"]
