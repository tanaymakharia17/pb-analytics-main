"""Top-level pytest config for pb-analytics.

The test suite covers `workers/writer.py` and `api/analytics/disk_queue.py`
as pure-Python modules — no docker, no live Kafka, no live Postgres. We
set up sys.path so `workers.*` and `analytics.*` import the same modules
the running services use.

Tests that need Django ORM mock `analytics.models` directly rather than
booting Django; tests that need Kafka build small fakes from the
confluent_kafka exceptions interface.
"""
import os
import sys
from pathlib import Path

# Resolve repo paths once so tests can import as if they were in-tree.
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))                       # for `workers.writer`
sys.path.insert(0, str(REPO_ROOT / "api"))               # for `analytics.*`

# Writer imports `import django` and calls django.setup() in main(); for
# unit tests we never reach main(), but importing writer.py at the top
# triggers `os.environ.setdefault("DJANGO_SETTINGS_MODULE", "api.settings")`
# which is harmless. We pre-set a minimal env so tests don't blow up on
# missing config when something does touch settings.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "api.settings")
os.environ.setdefault("DJANGO_DEBUG", "True")
os.environ.setdefault("DJANGO_SECRET_KEY", "test-secret-key")
os.environ.setdefault("POSTGRES_DB", "test")
os.environ.setdefault("POSTGRES_USER", "test")
os.environ.setdefault("POSTGRES_PASSWORD", "test")
os.environ.setdefault("POSTGRES_HOST", "localhost")
os.environ.setdefault("POSTGRES_PORT", "5432")
os.environ.setdefault("REDIS_HOST", "localhost")
os.environ.setdefault("REDIS_PORT", "6379")
os.environ.setdefault("CLICKHOUSE_HOST", "localhost")
os.environ.setdefault("CLICKHOUSE_PORT", "8123")
os.environ.setdefault("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
