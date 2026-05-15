# ─────────────────────────────────────────────────────────
# Stage 1 — builder: install Python deps into a clean venv
# ─────────────────────────────────────────────────────────
FROM python:3.11-slim-bullseye AS builder

WORKDIR /build

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt \
    && /opt/venv/bin/python -m compileall /opt/venv/lib


# ─────────────────────────────────────────────────────────
# Stage 2 — runtime: lean final image
# ─────────────────────────────────────────────────────────
FROM python:3.11-slim-bullseye AS runtime

RUN groupadd --gid 1001 appgroup \
    && useradd --uid 1001 --gid appgroup --no-create-home appuser

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DATABASE_PATH=data/spotify.db \
    MODEL_NAME=gpt-4o-mini \
    LOG_LEVEL=INFO \
    MAX_RETRIES=3 \
    PORT=8080

COPY app/       ./app/
COPY scripts/   ./scripts/
COPY frontend/  ./frontend/
COPY data/      ./data/

RUN chown -R appuser:appgroup /app/data

USER appuser

EXPOSE 8080

# Seed DB on first run if missing, then start server.
# Cloud Run injects $PORT automatically.
CMD ["sh", "-c", \
  "[ -f \"$DATABASE_PATH\" ] || python scripts/load_data.py --db-path \"$DATABASE_PATH\" \
   && uvicorn app.main:app --host 0.0.0.0 --port \"${PORT}\""]
