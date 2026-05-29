# Writer image — builds from the REPO ROOT context so we can include
# both api/ (for analytics.* imports) and workers/ in the image.
#
# Build with:
#   docker build -f workers/Dockerfile -t pb-analytics-writer .
#
# Or, in docker compose:
#   writer:
#     build:
#       context: .
#       dockerfile: workers/Dockerfile

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/api

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    librdkafka-dev \
    && rm -rf /var/lib/apt/lists/*

COPY workers/requirements.txt /tmp/requirements.txt
RUN pip install --default-timeout=300 --retries 10 -r /tmp/requirements.txt

# api/ first so the writer can import analytics.* via PYTHONPATH=/app/api.
COPY api /app/api
COPY workers/writer.py /app/writer.py

# Drop root — uid 1001 used uniformly across all pb-analytics images.
RUN groupadd -r -g 1001 app \
    && useradd -r -u 1001 -g app -d /app -s /sbin/nologin app \
    && chown -R app:app /app
USER 1001:1001

CMD ["python", "-u", "writer.py"]
