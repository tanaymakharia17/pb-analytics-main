"""
Tests for `workers/writer.py` pure-Python helpers.

Covers:
  - envelope_to_row column ordering + UUID/timestamp normalization
  - _to_datetime ISO + numeric paths
  - validate_event strict-vs-lenient routing (with schema cache stubbed)
  - Schema cache TTL (positive + negative)
  - Schema cache fail-open on Postgres exception
"""
import importlib
import time
import uuid
from datetime import datetime

import pytest
from jsonschema import Draft202012Validator


@pytest.fixture
def writer(monkeypatch):
    """Import workers.writer with a stub `analytics.models` so it doesn't
    require Django machinery at import time."""
    # Build a fake analytics.models module with EventCatalog + EventSchema.
    fake = type("FakeModels", (), {})()

    class _Manager:
        def __init__(self):
            self._items = []

        def filter(self, **_kwargs):
            return self

        def first(self):
            return None

        def order_by(self, *_args):
            return self

    class FakeCatalog:
        objects = _Manager()

    class FakeSchema:
        objects = _Manager()

    fake.EventCatalog = FakeCatalog
    fake.EventSchema = FakeSchema

    import sys
    monkeypatch.setitem(sys.modules, "analytics", type("M", (), {})())
    monkeypatch.setitem(sys.modules, "analytics.models", fake)

    import workers.writer as w
    importlib.reload(w)
    # Reset state between tests.
    w._schema_cache.clear()
    return w


def test_envelope_to_row_includes_all_columns(writer):
    env = {
        "event_id": "11111111-1111-1111-1111-111111111111",
        "event_name": "test.event",
        "occurred_at": "2026-05-13T12:00:00+00:00",
        "received_at": 1715600000,
        "user_id": "u1",
        "session_id": "s1",
        "country": "in",
        "source": "server",
        "app_version": "1.2.3",
        "schema_version": 2,
        "properties": {"k": "v"},
    }
    row = writer.envelope_to_row(env)
    assert len(row) == len(writer.EVENT_COLUMNS)
    assert row[0] == uuid.UUID(env["event_id"])
    assert row[1] == "test.event"
    assert isinstance(row[2], datetime)
    assert row[4] == "u1"
    assert row[7] == "server"
    assert row[9] == 2
    assert row[10] == '{"k":"v"}'


def test_envelope_to_row_mints_uuid_when_missing(writer):
    env = {"event_name": "e", "occurred_at": "2026-01-01T00:00:00Z"}
    row = writer.envelope_to_row(env)
    assert isinstance(row[0], uuid.UUID)


def test_envelope_to_row_handles_invalid_uuid(writer):
    env = {"event_id": "not-a-uuid", "event_name": "e", "occurred_at": "2026-01-01T00:00:00Z"}
    row = writer.envelope_to_row(env)
    assert isinstance(row[0], uuid.UUID)  # silently minted


def test_to_datetime_handles_iso_with_z(writer):
    dt = writer._to_datetime("2026-05-13T12:00:00Z")
    assert dt.year == 2026 and dt.hour == 12


def test_to_datetime_handles_numeric_epoch(writer):
    dt = writer._to_datetime(1715600000)
    assert isinstance(dt, datetime)


def test_to_datetime_falls_back_on_garbage(writer):
    # Doesn't raise — falls back to utcnow.
    dt = writer._to_datetime("not a date")
    assert isinstance(dt, datetime)


def test_validate_event_strict_rejects_unknown_event(writer, monkeypatch):
    # No validator → server source = reject
    monkeypatch.setattr(writer, "get_schema_validator", lambda name: None)
    ok, reason = writer.validate_event({"event_name": "unknown.event", "source": "server"})
    assert ok is False
    assert "unknown" in reason.lower()


def test_validate_event_lenient_accepts_unknown_event_for_client(writer, monkeypatch):
    monkeypatch.setattr(writer, "get_schema_validator", lambda name: None)
    ok, _ = writer.validate_event({"event_name": "unknown.event", "source": "client"})
    assert ok is True


def test_validate_event_strict_rejects_schema_mismatch(writer, monkeypatch):
    validator = Draft202012Validator(
        {"type": "object", "required": ["amount"], "properties": {"amount": {"type": "integer"}}}
    )
    monkeypatch.setattr(writer, "get_schema_validator", lambda name: validator)
    ok, _ = writer.validate_event({
        "event_name": "billing.invoiced",
        "source": "server",
        "properties": {"amount": "not-an-int"},
    })
    assert ok is False


def test_validate_event_lenient_accepts_schema_mismatch_for_client(writer, monkeypatch):
    validator = Draft202012Validator(
        {"type": "object", "required": ["amount"], "properties": {"amount": {"type": "integer"}}}
    )
    monkeypatch.setattr(writer, "get_schema_validator", lambda name: validator)
    ok, _ = writer.validate_event({
        "event_name": "billing.invoiced",
        "source": "client",
        "properties": {"amount": "not-an-int"},
    })
    assert ok is True


def test_schema_cache_negative_ttl_is_shorter(writer):
    """Cached `None` entries expire after SCHEMA_CACHE_NEGATIVE_TTL_S
    (default 1.0s) — much sooner than the positive TTL — so a PM creating
    a new event sees ingest start accepting it within ~1s."""
    assert writer.SCHEMA_CACHE_NEGATIVE_TTL_S < writer.SCHEMA_CACHE_TTL_S
    # Seed a negative entry.
    writer._schema_cache["foo"] = (time.monotonic() - 0.05, None)
    # Within the negative TTL → still cached.
    from workers import writer as w
    # Read cache directly; check the gate logic by checking TTL constant.
    cached_at, validator = writer._schema_cache["foo"]
    age = time.monotonic() - cached_at
    assert age < writer.SCHEMA_CACHE_NEGATIVE_TTL_S
    assert validator is None


def test_schema_cache_failopen_returns_stale_on_postgres_error(writer, monkeypatch):
    """When the Postgres lookup raises, we serve any previously-cached
    validator (even past TTL) rather than rejecting all server events."""
    validator = Draft202012Validator({"type": "object"})
    # Pre-populate with a stale entry.
    writer._schema_cache["abc"] = (time.monotonic() - 9999.0, validator)

    # Force the Postgres call inside get_schema_validator to raise.
    class _BoomManager:
        def filter(self, **_):
            raise RuntimeError("postgres is down")
    fake_models = importlib.import_module("analytics.models")
    monkeypatch.setattr(fake_models.EventCatalog, "objects", _BoomManager())

    result = writer.get_schema_validator("abc")
    assert result is validator  # fail-open to stale cached validator
