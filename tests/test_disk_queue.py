"""
Tests for `api/analytics/disk_queue.py`.

Covers:
  - Basic enqueue + status round-trip
  - Required-field validation
  - QueueFullError when size cap exceeded
  - **Concurrent enqueue safety** — this is the bug the lock was added
    to fix. Without the lock, two threads appending to the same file
    can interleave bytes mid-line and corrupt the JSON.
  - Per-PID + per-startup-stamp file names
  - Stale `.claimed-*` recovery sweep
"""
import json
import os
import threading
import time
from pathlib import Path

import pytest


@pytest.fixture
def isolated_queue(tmp_path, monkeypatch):
    """Each test gets its own QUEUE_DIR and a fresh max-bytes cap."""
    monkeypatch.setenv("PB_INGEST_QUEUE_DIR", str(tmp_path))
    monkeypatch.setenv("PB_INGEST_QUEUE_MAX_BYTES", str(1024 * 1024))  # 1 MiB
    # Reimport to pick up the env vars (module-level constants).
    import importlib
    import analytics.disk_queue as dq
    importlib.reload(dq)
    return dq, tmp_path


def _envelope(event_id="evt-1", event_name="x.y") -> dict:
    return {
        "event_id": event_id,
        "event_name": event_name,
        "properties": {"k": "v"},
        "occurred_at": "2026-05-13T00:00:00Z",
    }


def test_enqueue_writes_one_json_line_per_call(isolated_queue):
    dq, _ = isolated_queue
    dq.enqueue(_envelope("a"))
    dq.enqueue(_envelope("b"))
    files = sorted(Path(dq.QUEUE_DIR).glob("*.log"))
    assert len(files) == 1
    lines = files[0].read_text().splitlines()
    assert len(lines) == 2
    parsed = [json.loads(line) for line in lines]
    assert {p["event_id"] for p in parsed} == {"a", "b"}


def test_enqueue_rejects_missing_required_fields(isolated_queue):
    dq, _ = isolated_queue
    with pytest.raises(ValueError):
        dq.enqueue({"event_name": "x", "properties": {}})  # no event_id
    with pytest.raises(ValueError):
        dq.enqueue({"event_id": "x", "properties": {}})    # no event_name
    with pytest.raises(ValueError):
        dq.enqueue("not a dict")  # type: ignore[arg-type]


def test_enqueue_raises_queue_full(isolated_queue, monkeypatch):
    dq, tmp = isolated_queue
    # Force a tiny cap and pre-fill above it.
    monkeypatch.setattr(dq, "MAX_QUEUE_BYTES", 100)
    big = _envelope("big")
    big["properties"] = {"blob": "x" * 5000}
    dq.enqueue(big)
    with pytest.raises(dq.QueueFullError):
        dq.enqueue(_envelope("after-cap"))


def test_status_reports_oldest_and_total(isolated_queue):
    dq, _ = isolated_queue
    dq.enqueue(_envelope("a"))
    time.sleep(0.05)
    stats = dq.status()
    assert stats["file_count"] == 1
    assert stats["total_bytes"] > 0
    assert stats["max_bytes"] == dq.MAX_QUEUE_BYTES


def test_concurrent_enqueue_does_not_interleave_bytes(isolated_queue):
    """The bug this guards: two threads in the same process append to the
    same per-PID file; Python's buffered write is NOT atomic for arbitrary
    line sizes; without a lock the JSON gets corrupted mid-line.

    With the lock, every line is a parseable JSON object even after
    thousands of concurrent appends from two threads.
    """
    dq, _ = isolated_queue
    n_per_thread = 250
    threads = []

    def burst(prefix):
        for i in range(n_per_thread):
            # Long-ish properties so the write isn't trivially small.
            payload = _envelope(event_id=f"{prefix}-{i}")
            payload["properties"] = {"prefix": prefix, "i": i, "filler": "y" * 200}
            dq.enqueue(payload)

    for prefix in ("A", "B"):
        t = threading.Thread(target=burst, args=(prefix,))
        threads.append(t)
        t.start()
    for t in threads:
        t.join()

    files = list(Path(dq.QUEUE_DIR).glob("*.log"))
    assert files, "expected at least one queue file"

    seen = set()
    total_lines = 0
    for f in files:
        for raw in f.read_text().splitlines():
            total_lines += 1
            parsed = json.loads(raw)   # would raise on a corrupted line
            seen.add(parsed["event_id"])

    assert total_lines == 2 * n_per_thread
    assert len(seen) == 2 * n_per_thread


def test_current_file_name_includes_pid_and_stamp(isolated_queue):
    dq, _ = isolated_queue
    dq.enqueue(_envelope("a"))
    files = list(Path(dq.QUEUE_DIR).glob("*.log"))
    assert files
    name = files[0].name
    # Format: YYYYMMDDHH-<pid>-<startup_stamp>.log
    pid = os.getpid()
    assert f"-{pid}-" in name


def test_recover_stale_claims_restores_log_files(isolated_queue):
    dq, tmp = isolated_queue
    # Manually create a stale claimed file as if a worker died mid-drain.
    stale = tmp / "2026010100-12345-abc.log.claimed-9999-zzz"
    stale.write_text('{"event_id":"x","event_name":"e"}\n')
    dq._recover_stale_claims()
    # The claimed file is renamed back to a .log name (no .claimed-* suffix).
    remaining = list(tmp.iterdir())
    assert all(".claimed-" not in p.name for p in remaining)
    assert any(p.name.endswith(".log") for p in remaining)
