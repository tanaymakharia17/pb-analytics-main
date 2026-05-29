FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --default-timeout=300 --retries 10 -r requirements.txt

COPY . .

# Drop root — uid 1001 used uniformly across all pb-analytics images.
RUN groupadd -r -g 1001 app \
    && useradd -r -u 1001 -g app -d /app -s /sbin/nologin app \
    && chown -R app:app /app
USER 1001:1001

EXPOSE 8501

CMD ["streamlit", "run", "main.py", \
     "--server.port=8501", \
     "--server.address=0.0.0.0", \
     "--server.headless=true", \
     "--browser.gatherUsageStats=false"]
