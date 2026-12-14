FROM python:3.12-slim AS backend

# System deps for PDF parsing (PyMuPDF) and OCR (Tesseract).
# curl lets Heroku stream release-phase (migration) output back to `git push`.
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    tesseract-ocr \
    tesseract-ocr-eng \
    tesseract-ocr-vie \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy and install Python deps first (layer caching)
COPY pyproject.toml ./
RUN pip install --no-cache-dir .

# Copy application code
COPY alembic.ini ./
COPY alembic/ ./alembic/
COPY app/ ./app/

# Create a non-root runtime user and grant ownership of /app
RUN mkdir -p /app/uploads \
    && useradd --uid 10001 --create-home --shell /usr/sbin/nologin appuser \
    && chown -R appuser:appuser /app

USER appuser

# Expose the port Heroku assigns via $PORT
EXPOSE ${PORT:-8000}

# Start with gunicorn (migrations run in Heroku release phase or compose command).
# Auth rate limits are stored in the database, so WEB_CONCURRENCY can be
# raised for multi-worker deploys. Default stays conservative because the
# AI batch worker is still in-process.
CMD gunicorn app.main:app \
    --worker-class uvicorn.workers.UvicornWorker \
    --bind 0.0.0.0:${PORT:-8000} \
    --workers ${WEB_CONCURRENCY:-1} \
    --timeout 120
