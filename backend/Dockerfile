# Local development image for the GeoIntel backend (used by docker-compose.yml).
#
# It installs exactly the hash-locked dependency set that the production
# all-in-one image uses (deploy/unraid/Dockerfile.all-in-one): same Python
# minor version as the lock files (3.11), `--require-hashes`, no open ranges
# from pyproject.toml. The process runs as an unprivileged user.
FROM python:3.11-slim-bookworm@sha256:a83ba18aef0f865b1a4a611c2cf460fe446f2795673bbb9fe43be570439e3b39

WORKDIR /app

ARG GEOINTEL_INSTALL_AI=false
ARG GEOINTEL_TORCH_INDEX_URL=https://download.pytorch.org/whl/cu126
# Match the owner of the bind-mounted ./storage directory on Linux hosts.
ARG GEOINTEL_UID=1000
ARG GEOINTEL_GID=1000

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    gdal-bin \
    libgl1 \
    libglib2.0-0 \
    libgdal-dev \
    libgeos-dev \
    libproj-dev \
    libpq-dev \
    libsm6 \
    libx11-6 \
    libxcb1 \
    libxext6 \
    libxrender1 \
    proj-bin \
    && rm -rf /var/lib/apt/lists/*

COPY requirements-runtime.lock requirements-ai-linux.lock requirements-build-tools.lock /app/
RUN pip install --no-cache-dir --require-hashes -r requirements-runtime.lock \
    && if [ "$GEOINTEL_INSTALL_AI" = "true" ]; then \
         pip install --no-cache-dir --require-hashes \
           --index-url https://pypi.org/simple \
           --extra-index-url "$GEOINTEL_TORCH_INDEX_URL" \
           -r requirements-ai-linux.lock; \
       fi \
    && pip install --no-cache-dir --require-hashes -r requirements-build-tools.lock \
    && pip check

COPY . /app
RUN python scripts/gis_import_smoke.py \
    && groupadd --system --gid "$GEOINTEL_GID" geointel \
    && useradd --system --uid "$GEOINTEL_UID" --gid geointel --home-dir /app --shell /usr/sbin/nologin geointel \
    && mkdir -p /app/storage /app/models \
    && chown -R geointel:geointel /app/storage /app/models

USER geointel

EXPOSE 8000

CMD ["sh", "/app/docker_start.sh"]
