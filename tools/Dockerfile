FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    librdkafka-dev \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --default-timeout=300 --retries 10 confluent-kafka==2.4.0

COPY setup_kafka.py .

# Drop root — uid 1001 used uniformly across all pb-analytics images.
RUN groupadd -r -g 1001 app \
    && useradd -r -u 1001 -g app -d /app -s /sbin/nologin app \
    && chown -R app:app /app
USER 1001:1001

CMD ["python", "-u", "setup_kafka.py"]
