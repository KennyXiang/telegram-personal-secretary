FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    SECRETARY_DATA_DIR=/data SECRETARY_CONFIG=/app/config.toml TZ=UTC
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -u 1000 -m secretary && mkdir /data && chown secretary /data
COPY core core
COPY channels channels
COPY skills skills
COPY migrations migrations
COPY prompts prompts
COPY config.example.toml .
USER secretary
CMD ["python", "-m", "core.app"]
