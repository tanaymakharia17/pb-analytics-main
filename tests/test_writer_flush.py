"""
Tests for `workers/writer.py::_flush` — the function that owns
ClickHouse insertion, DLQ-on-give-up, and offset commit ordering.

This is the most important test in the suite: a regression here causes
silent data loss in production.
"""
import importlib
import sys
import uuid
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture
def writer(monkeypatch):
    """Import workers.writer with stubbed analytics.models."""
    fake = type("FakeModels", (), {})()
    class _Mgr:
        def filter(self, **_): return self
        def first(self): return None
        def order_by(self, *_): return self
    class _Cat: objects = _Mgr()
    class _Sch: objects = _Mgr()
    fake.EventCatalog = _Cat
    fake.EventSchema = _Sch
    monkeypatch.setitem(sys.modules, "analytics", type("M", (), {})())
    monkeypatch.setitem(sys.modules, "analytics.models", fake)

    import workers.writer as w
    importlib.reload(w)
    return w


def _make_message(payload_bytes=b'{"event_id":"e","event_name":"x","properties":{}}'):
    """A minimal stand-in for confluent_kafka.Message."""
    m = MagicMock()
    m.value.return_value = payload_bytes
    m.offset.return_value = 0
    m.error.return_value = None
    return m


def _make_row(event_id="11111111-1111-1111-1111-111111111111"):
    return (uuid.UUID(event_id), "x", "2026-01-01T00:00:00", None, "u", "s", "in", "server", "1.0", 1, "{}")


def test_flush_success_inserts_then_commits_then_marks_dedup_and_heartbeats(writer, monkeypatch):
    ch = MagicMock()
    consumer = MagicMock()
    dlq = MagicMock()

    marked = []
    heartbeats = []
    monkeypatch.setattr(writer, "_mark_seen", lambda ids: marked.extend(ids))
    monkeypatch.setattr(writer, "_write_heartbeat", lambda: heartbeats.append(True))

    rows = [_make_row()]
    messages = [_make_message()]

    writer._flush(ch, consumer, dlq, rows, messages)

    ch.insert.assert_called_once()
    consumer.commit.assert_called_once_with(asynchronous=False)
    assert marked == [str(rows[0][0])]
    assert heartbeats == [True]


def test_flush_dedup_only_batch_commits_without_inserting(writer, monkeypatch):
    """A batch where every event was dedup'd has no rows but still has
    Kafka messages. The function must commit offsets — otherwise those
    messages get re-read forever."""
    ch = MagicMock()
    consumer = MagicMock()
    dlq = MagicMock()
    monkeypatch.setattr(writer, "_mark_seen", lambda ids: None)

    writer._flush(ch, consumer, dlq, [], [_make_message(), _make_message()])

    ch.insert.assert_not_called()
    consumer.commit.assert_called_once_with(asynchronous=False)


def test_flush_dlqs_full_original_payload_per_row_on_terminal_failure(writer, monkeypatch):
    """The agent-flagged regression: on terminal CH failure, the writer used
    to serialize {event_id, event_name, occurred_at} into one summary
    message and discard `properties`. After the fix, every original
    message's bytes go to the DLQ verbatim."""
    ch = MagicMock()
    ch.insert.side_effect = RuntimeError("clickhouse unreachable")
    consumer = MagicMock()
    dlq = MagicMock()

    monkeypatch.setattr(writer.time, "sleep", lambda _s: None)
    monkeypatch.setattr(writer, "_mark_seen", lambda ids: None)
    monkeypatch.setattr(writer, "_write_heartbeat", lambda: None)

    rows = [_make_row("00000000-0000-0000-0000-000000000001"),
            _make_row("00000000-0000-0000-0000-000000000002")]
    payloads = [b'{"event_id":"1","event_name":"x","properties":{"big":"value-1"}}',
                b'{"event_id":"2","event_name":"x","properties":{"big":"value-2"}}']
    messages = [_make_message(payloads[0]), _make_message(payloads[1])]

    routed = []

    def fake_route(_dlq_producer, payload, reason):
        routed.append((payload, reason))

    monkeypatch.setattr(writer, "_route_to_dlq", fake_route)

    writer._flush(ch, consumer, dlq, rows, messages)

    # 3 retries → still calls insert 3 times.
    assert ch.insert.call_count == 3
    # Every message's FULL bytes land in DLQ — not a summary.
    assert len(routed) == 2
    routed_payloads = [r[0] for r in routed]
    assert payloads[0] in routed_payloads
    assert payloads[1] in routed_payloads
    # All reasons include the trigger string.
    assert all("ch_insert_failed_3x" in r[1] for r in routed)
    # Offsets STILL commit (so we don't reprocess) — but now the data is
    # recoverable from DLQ because we preserved full bytes.
    consumer.commit.assert_called_once_with(asynchronous=False)


def test_flush_does_not_call_mark_seen_on_failure(writer, monkeypatch):
    """The Redis dedup write must NOT happen if the ClickHouse insert
    didn't succeed. Otherwise replay-from-DLQ silently skips the events
    as duplicates and they vanish for good."""
    ch = MagicMock()
    ch.insert.side_effect = RuntimeError("ch down")
    consumer = MagicMock()
    dlq = MagicMock()

    monkeypatch.setattr(writer.time, "sleep", lambda _s: None)
    monkeypatch.setattr(writer, "_route_to_dlq", lambda *a, **k: None)
    monkeypatch.setattr(writer, "_write_heartbeat", lambda: None)

    marked = []
    monkeypatch.setattr(writer, "_mark_seen", lambda ids: marked.extend(ids))

    writer._flush(ch, consumer, dlq, [_make_row()], [_make_message()])

    assert marked == []  # never reached


def test_flush_retries_three_times_with_backoff_before_giving_up(writer, monkeypatch):
    """The exponential-backoff retry must run exactly 3 times when CH
    keeps failing. Earlier success short-circuits."""
    ch = MagicMock()
    # First two attempts fail, third succeeds.
    ch.insert.side_effect = [RuntimeError("blip"), RuntimeError("blip"), None]
    consumer = MagicMock()
    dlq = MagicMock()

    sleeps = []
    monkeypatch.setattr(writer.time, "sleep", lambda s: sleeps.append(s))
    monkeypatch.setattr(writer, "_mark_seen", lambda ids: None)
    monkeypatch.setattr(writer, "_write_heartbeat", lambda: None)

    writer._flush(ch, consumer, dlq, [_make_row()], [_make_message()])

    assert ch.insert.call_count == 3
    # The sleeps are 1, 2 (only the failures sleep; the successful third
    # attempt doesn't sleep after).
    assert sleeps == [1, 2]
    consumer.commit.assert_called_once_with(asynchronous=False)
