FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# System deps for psycopg + confluent-kafka (librdkafka)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    librdkafka-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --default-timeout=300 --retries 10 -r requirements.txt

COPY . .

# Drop root — uid 1001 used uniformly across all pb-analytics images so
# bind-mount ownership is predictable on the EC2.
RUN groupadd -r -g 1001 app \
    && useradd -r -u 1001 -g app -d /app -s /sbin/nologin app \
    && chown -R app:app /app
USER 1001:1001

EXPOSE 8000 8001
