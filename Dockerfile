# syntax=docker/dockerfile:1.7
#
# Gesundheitsakte - single container: FastAPI backend + built frontend, data in the /data volume.
#
#   docker compose build                  # or: docker build -t gesundheitsakte:local .
#   GA_OCR=1 docker compose build         # with OCR (tesseract-ocr-deu + ocrmypdf)
#
# Stage 1 builds the frontend (node + pnpm), stage 2 installs the backend from uv.lock (python slim + uv).
# The build context never contains data, PDFs or DICOM files (see .dockerignore).

ARG PYTHON_IMAGE=python:3.12-slim
ARG NODE_IMAGE=node:22-slim
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13

FROM ${UV_IMAGE} AS uv

# --- frontend --------------------------------------------------------------------------------------
FROM ${NODE_IMAGE} AS frontend
ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0 \
    CI=true
RUN corepack enable
WORKDIR /src/frontend
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN --mount=type=cache,id=pnpm-store,target=/root/.local/share/pnpm/store \
    pnpm install --frozen-lockfile
COPY frontend/ ./
# The API types (schema.d.ts) are only needed for type checking; vite build strips type-only imports.
RUN pnpm build

# --- runtime ---------------------------------------------------------------------------------------
FROM ${PYTHON_IMAGE} AS runtime
ARG OCR=0
LABEL org.opencontainers.image.title="Gesundheitsakte" \
      org.opencontainers.image.description="Selbst gehostete Gesundheitsakte (kein Medizinprodukt)" \
      org.opencontainers.image.licenses="AGPL-3.0-or-later"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/backend/.venv \
    PATH="/app/backend/.venv/bin:${PATH}" \
    GA_DATA_DIR=/data \
    GA_HOST=0.0.0.0 \
    GA_PORT=8000 \
    GA_CATALOG_DIR=/app/catalog \
    GA_FRONTEND_DIST=/app/frontend/dist \
    GA_DEMO_DIR=/app/demo \
    GA_EVALS_DIR=/app/evals \
    TZ=Europe/Berlin

# OCR tools only on request (adds ~350 MB): German Tesseract data, Ghostscript and qpdf for OCRmyPDF.
RUN if [ "$OCR" = "1" ]; then \
        apt-get update \
        && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-deu ghostscript qpdf pngquant \
        && rm -rf /var/lib/apt/lists/*; \
    fi

COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app/backend

# Dependencies first (cached layer), then the project itself (installed editable, so the app finds
# /app/backend/migrations, /app/catalog and /app/demo next to it).
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ "$OCR" = "1" ]; then extra="--extra ocr"; else extra=""; fi; \
    uv sync --locked --no-dev --no-install-project $extra
COPY backend/ ./
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ "$OCR" = "1" ]; then extra="--extra ocr"; else extra=""; fi; \
    uv sync --locked --no-dev $extra

COPY catalog/ /app/catalog/
COPY demo/generate/ /app/demo/generate/
COPY evals/ /app/evals/
COPY integrations/home_assistant/custom_components/ /app/integrations/home_assistant/custom_components/
COPY LICENSE /app/LICENSE
COPY --from=frontend /src/frontend/dist /app/frontend/dist

# Non-root user; the data volume is the only writable place (plus /tmp).
RUN groupadd --system --gid 10001 ga \
    && useradd --system --uid 10001 --gid ga --home-dir /data --no-create-home --shell /usr/sbin/nologin ga \
    && mkdir -p /data \
    && chown ga:ga /data \
    && chmod 0700 /data
USER ga:ga
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=4).status == 200 else 1)"]

CMD ["app", "serve"]
