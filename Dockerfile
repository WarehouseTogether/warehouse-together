# syntax=docker/dockerfile:1.7
FROM node:20.19.5-slim AS frontend
WORKDIR /source/gui
COPY gui/package.json gui/package-lock.json ./
RUN npm ci --ignore-scripts
COPY gui/ ./
RUN mkdir -p ../Web/static && npm run build

FROM postgres:16.15-bookworm AS pgtools
RUN cp -L /usr/lib/*/libpq.so.5 /tmp/libpq.so.5

FROM python:3.11.13-slim-bookworm AS packages
WORKDIR /build
RUN apt-get update && apt-get install -y --no-install-recommends build-essential
COPY requirements.txt requirements.lock ./
RUN python -m pip install --no-cache-dir --upgrade pip==25.1.1 \
    && python -m pip install --no-cache-dir --require-hashes -r requirements.lock \
    && python -m pip check

FROM python:3.11.13-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl libpq5 liblz4-1 libzstd1 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=pgtools /tmp/libpq.so.5 /usr/local/lib/
COPY --from=pgtools /usr/lib/postgresql/16/bin/pg_dump /usr/lib/postgresql/16/bin/pg_restore /usr/local/bin/
RUN ldconfig && pg_dump --version && pg_restore --version
COPY --from=packages /usr/local/ /usr/local/
COPY . .
COPY --from=frontend /source/Web/static/neo/ /app/Web/static/neo/
RUN mkdir -p /var/lib/warehouse-together /backups /app/logs /run/warehouse-together/logs \
    && chmod 0770 /var/lib/warehouse-together /backups /app/logs /run/warehouse-together/logs \
    && chmod +x /app/warehouse-together /app/scripts/* \
    && test -s Web/static/neo/index.html && test -s Web/engine/allocation/opportunities.py \
    && test -s Handset_Server/process_catalog/manifest.json && test -s Web/page_system/catalog/manifest.json
USER 1000:0

FROM runtime AS app
