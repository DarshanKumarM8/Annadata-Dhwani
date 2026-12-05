# Backend API. Build from the repo root:  docker build -f backend/Dockerfile .
# Multi-arch base (amd64 and arm64): asyncpg, bcrypt and uvloop ship arm64 wheels, so the free Oracle ARM server works.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN useradd --create-home --uid 10001 app
WORKDIR /srv

COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt

# config.py takes the repo root as two levels above backend/app, so keep the repo layout under /srv
COPY backend backend
COPY db db
COPY contracts contracts
COPY audio audio
RUN mkdir -p audio/mix media && chown -R app:app audio/mix media

USER app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=40s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"

# ONE worker: the job worker, auction closer, sweeper and WebSocket hub are in-process loops started at start-up
# (app/main.py lifespan). A second worker would run each loop twice and would not see the other's WebSocket clients.
CMD ["uvicorn", "app.main:app", "--app-dir", "backend", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", \
     "--proxy-headers", "--forwarded-allow-ips", "*"]
