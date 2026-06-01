# PSX Dashboard — backend image
# Python 3.12 base: your deps (pandas 3.x, numba, pandas-ta 0.4.x) only publish
# wheels for Python 3.11+, so an older base (e.g. Playwright's jammy image on
# 3.10) fails with "No matching distribution". Chromium + its OS libs are added
# below via `playwright install --with-deps`.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# Install Python deps first so Docker layer-caching skips this step when only
# app code changes (much faster redeploys).
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && pip install --no-cache-dir -r requirements.txt

# Install Chromium AND the OS libraries it needs (apt) for the scrapers.
RUN playwright install --with-deps chromium

# App code
COPY . .

EXPOSE 8000

# On boot: apply DB migrations to Neon, then start the API.
# Single uvicorn worker on purpose: your pipeline uses an in-process lock
# (_pipeline_lock) and SSE streaming, which assume one process. The Worker in
# front pins all traffic to ONE container instance, so this stays correct.
# `alembic upgrade head` is idempotent — safe to run on every container start.
CMD ["sh", "-c", "alembic upgrade head && uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
