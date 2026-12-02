FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATABASE_PATH=/data/buddy.db \
    UPLOADS_DIR=/data/uploads \
    COOKIE_SECURE=true

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY static ./static

RUN groupadd --system buddy \
    && useradd --system --gid buddy --create-home buddy \
    && mkdir -p /data/uploads \
    && chown -R buddy:buddy /app /data

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\", \"8000\")}/api/health', timeout=4)"

# Fix runtime mount permissions on /data if started as root (e.g., Render persistent disk), then drop to 'buddy'.
CMD ["sh", "-c", "if [ \"$(id -u)\" = \"0\" ]; then mkdir -p /data/uploads && chown -R buddy:buddy /data && exec su -s /bin/sh buddy -c \"exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}\"; else exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}; fi"]
