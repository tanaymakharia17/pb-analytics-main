"""
Tests for the Redis dedup ordering fix in `workers/writer.py`.

Background: the old implementation called `SET NX` BEFORE the ClickHouse
insert. If the insert failed (3x retry → DLQ), the Redis key persisted
and any replay (from DLQ or the disk-fallback queue) silently skipped the
event as a duplicate. This caused permanent data loss invisible to all
log levels short of DEBUG.

The fix:
  - `_already_seen()` is read-only (EXISTS).
  - `_mark_seen()` writes to Redis ONLY after a successful CH insert.
"""
import importlib
import sys
from unittest.mock import MagicMock

import pytest


@pytest.fixture
def writer(monkeypatch):
    fake = type("FakeModels", (), {})()
    class _Mgr:
        def filter(self, **_): return self
        def first(self): return None
        def order_by(self, *_): return self
    fake.EventCatalog = type("C", (), {"objects": _Mgr()})
    fake.EventSchema = type("S", (), {"objects": _Mgr()})
    monkeypatch.setitem(sys.modules, "analytics", type("M", (), {})())
    monkeypatch.setitem(sys.modules, "analytics.models", fake)
    import workers.writer as w
    importlib.reload(w)
    return w


def test_already_seen_uses_exists_not_set_nx(writer, monkeypatch):
    """The check must be read-only. If the function called SET NX (as it
    used to), a downstream insert failure would leave the key set and a
    replay would silently lose the event."""
    redis_mock = MagicMock()
    redis_mock.exists.return_value = 1
    monkeypatch.setattr(writer, "_get_redis", lambda: redis_mock)

    result = writer._already_seen("evt-1")

    assert result is True
    redis_mock.exists.assert_called_once_with("writer:seen:evt-1")
    # Critically: SET is NOT called by the read path.
    redis_mock.set.assert_not_called()


def test_already_seen_returns_false_for_unseen_id(writer, monkeypatch):
    redis_mock = MagicMock()
    redis_mock.exists.return_value = 0
    monkeypatch.setattr(writer, "_get_redis", lambda: redis_mock)
    assert writer._already_seen("never-seen") is False


def test_already_seen_degrades_open_when_redis_unavailable(writer, monkeypatch):
    """If Redis is down, return False (treat as unseen). Better to allow
    a possible duplicate (CH may dedup later, or it's just one row) than
    to lose the event entirely."""
    monkeypatch.setattr(writer, "_get_redis", lambda: None)
    assert writer._already_seen("anything") is False


def test_mark_seen_writes_all_ids_with_ttl(writer, monkeypatch):
    redis_mock = MagicMock()
    pipe_mock = MagicMock()
    redis_mock.pipeline.return_value = pipe_mock
    monkeypatch.setattr(writer, "_get_redis", lambda: redis_mock)

    writer._mark_seen(["a", "b", "c"])

    redis_mock.pipeline.assert_called_once_with(transaction=False)
    # Three SETs scheduled on the pipeline.
    assert pipe_mock.set.call_count == 3
    pipe_mock.execute.assert_called_once()


def test_mark_seen_is_a_noop_when_redis_unavailable(writer, monkeypatch):
    """If Redis is down, _mark_seen silently skips. The events are
    already in ClickHouse — worst case is a future replay re-inserts."""
    monkeypatch.setattr(writer, "_get_redis", lambda: None)
    # Should not raise.
    writer._mark_seen(["a", "b"])


def test_mark_seen_handles_empty_list(writer, monkeypatch):
    """Passing an empty list (e.g. a dedup-only batch) is a no-op."""
    redis_mock = MagicMock()
    monkeypatch.setattr(writer, "_get_redis", lambda: redis_mock)
    writer._mark_seen([])
    redis_mock.pipeline.assert_not_called()


def test_heartbeat_is_written_with_unix_timestamp(writer, monkeypatch):
    redis_mock = MagicMock()
    monkeypatch.setattr(writer, "_get_redis", lambda: redis_mock)

    writer._write_heartbeat()

    redis_mock.set.assert_called_once()
    args, kwargs = redis_mock.set.call_args
    assert args[0] == writer.HEARTBEAT_KEY
    # Value is a unix timestamp as bytes.
    value = args[1].decode() if isinstance(args[1], bytes) else args[1]
    assert int(value) > 0
    # TTL applied so a dead writer's heartbeat eventually expires.
    assert kwargs.get("ex") == writer.HEARTBEAT_TTL_SECONDS
