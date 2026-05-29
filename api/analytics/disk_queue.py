"""
Disk fallback queue for django-ingest.

When the Kafka producer can't deliver an event (broker unreachable, buffer
full, timeout, etc.) the ingest view writes the envelope to a local
append-only log file and returns 202 to the client. A background task
drains these files back into Kafka when the broker recovers.

Files live at ``/app/queue/YYYYMMDDHH-<pid>.log`` — one per hour, per
uvicorn worker, so multi-worker setups don't contend on a single file.
Each file is a newline-delimited JSON log (one envelope per line).

Size cap: if the queue directory exceeds ``PB_INGEST_QUEUE_MAX_BYTES``
(default 500 MB), ``enqueue`` raises ``QueueFullError``. The ingest view
then returns 503 to the client so they back off instead of silently
growing the queue past useful size.

Durability: the queue directory is bind-mounted from the host in
docker-compose, so a container restart keeps the file contents. On
startup the drain loop picks up where it left off.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

QUEUE_DIR = Path(os.environ.get("PB_INGEST_QUEUE_DIR", "/app/queue"))
MAX_QUEUE_BYTES = int(os.environ.get("PB_INGEST_QUEUE_MAX_BYTES", str(500 * 1024 * 1024)))
DRAIN_INTERVAL_SECONDS = float(os.environ.get("PB_INGEST_QUEUE_DRAIN_INTERVAL", "5"))

# Lock serializing all enqueue() writes within a single process. Required
# because enqueue() is called both from the request-handler thread (via
# asyncio.to_thread on the producer's send path) AND from the librdkafka
# delivery callback thread when a buffered message fails. Python's
# `open(..., "a")` does buffered writes; without serialization, two
# concurrent appends to the same per-PID file can interleave bytes mid-line
# and corrupt the JSON. The lock is per-process; per-PID filenames keep
# different worker processes from contending in the first place.
_enqueue_lock = threading.Lock()


class QueueFullError(Exception):
    """Raised when the on-disk queue exceeds the configured size cap."""


# ── Path helpers ──────────────────────────────────────────────────────────

def _ensure_dir() -> None:
    QUEUE_DIR.mkdir(parents=True, exist_ok=True)


_STARTUP_STAMP = f"{int(time.time()):x}"


def _current_file() -> Path:
    """Current hour's queue file, per uvicorn worker PID + startup stamp.

    The startup stamp prevents a race where a worker crashes and the OS
    recycles its PID within the same hour: the new worker with the same
    PID would otherwise write to an old worker's file concurrently with
    the drain task, interleaving JSON lines.
    """
    hour = time.strftime("%Y%m%d%H", time.gmtime())
    return QUEUE_DIR / f"{hour}-{os.getpid()}-{_STARTUP_STAMP}.log"


def _iter_log_files() -> list[Path]:
    if not QUEUE_DIR.exists():
        return []
    return sorted(p for p in QUEUE_DIR.iterdir() if p.is_file() and p.suffix == ".log")


# ── Public API: enqueue + status ──────────────────────────────────────────

_MIN_REQUIRED_FIELDS = ("event_name", "event_id")


def enqueue(envelope: dict) -> None:
    """Append one envelope as a JSON line to the current hour's queue file.

    Raises :class:`QueueFullError` if the queue directory exceeds the size
    cap. Raises :class:`ValueError` if the envelope is missing the minimum
    fields required to replay it later — prevents disk fills with garbage
    that will only fail on drain anyway.

    Never raises for disk I/O — those propagate as OSError and the caller
    should treat them the same (fail the request with 503).
    """
    if not isinstance(envelope, dict):
        raise ValueError("envelope must be a dict")
    missing = [k for k in _MIN_REQUIRED_FIELDS if not envelope.get(k)]
    if missing:
        raise ValueError(f"envelope missing required fields: {missing}")

    _ensure_dir()
    if _total_bytes() > MAX_QUEUE_BYTES:
        raise QueueFullError(f"queue dir exceeds {MAX_QUEUE_BYTES} bytes")

    line = json.dumps(envelope, separators=(",", ":"), default=str) + "\n"
    # Serialize all appends to the same per-PID file. Two threads in the
    # same process (request handler + delivery-callback thread) would
    # otherwise interleave bytes within a line — Python's buffered
    # write is not atomic for arbitrary lengths even though write(2) is
    # for sub-PIPE_BUF writes. fsync omitted intentionally — the cost is
    # too high on the hot path; we accept losing at most 4 KiB of buffer
    # on a hard kernel crash.
    with _enqueue_lock:
        with open(_current_file(), "a", encoding="utf-8") as f:
            f.write(line)


def _total_bytes() -> int:
    total = 0
    for p in _iter_log_files():
        try:
            total += p.stat().st_size
        except OSError:
            pass
    return total


def status() -> dict:
    """Return queue statistics for /healthz.

    Takes an atomic snapshot of the file list by stat-ing once per file in
    a single pass. Includes claimed files (in-progress drains) so the
    reported total reflects ALL pending events, not just the idle ones.
    """
    if not QUEUE_DIR.exists():
        return {
            "file_count": 0, "total_bytes": 0,
            "oldest_file_age_seconds": 0, "max_bytes": MAX_QUEUE_BYTES,
        }
    now = time.time()
    total = 0
    file_count = 0
    oldest_mtime = None
    for p in QUEUE_DIR.iterdir():
        if not p.is_file():
            continue
        if not (p.suffix == ".log" or ".claimed-" in p.name):
            continue
        try:
            st = p.stat()
        except FileNotFoundError:
            continue
        file_count += 1
        total += st.st_size
        if oldest_mtime is None or st.st_mtime < oldest_mtime:
            oldest_mtime = st.st_mtime
    return {
        "file_count": file_count,
        "total_bytes": total,
        "oldest_file_age_seconds": int(now - oldest_mtime) if oldest_mtime else 0,
        "max_bytes": MAX_QUEUE_BYTES,
    }


# ── Drain loop ────────────────────────────────────────────────────────────

def _recover_stale_claims() -> None:
    """Startup sweep: rename any leftover `.claimed-*` files back to `.log`.

    If a worker was killed mid-drain, its claimed file is stranded. Any
    worker starting up sweeps the queue dir and releases those back for
    re-claim by renaming them to a generic `.log` name.
    """
    if not QUEUE_DIR.exists():
        return
    for p in QUEUE_DIR.iterdir():
        if ".claimed-" not in p.name:
            continue
        # Strip the `.claimed-<pid>-<stamp>` suffix to restore a .log name.
        new_name = p.name.split(".claimed-", 1)[0]
        # Avoid collision if another file already has that name
        target = p.with_name(new_name)
        if target.exists():
            target = p.with_name(f"{new_name}.recovered-{int(time.time())}")
        try:
            os.rename(p, target)
            log.info("disk_queue: recovered stale claim %s -> %s", p.name, target.name)
        except OSError as exc:
            log.info("disk_queue: could not recover %s: %s", p.name, exc)


async def drain_loop(produce_fn) -> None:
    """Background task that periodically drains queue files into Kafka.

    ``produce_fn`` is an async callable ``(event_name: str, value: bytes) -> None``
    that produces one message. It should raise on Kafka failure so the
    drain loop knows to back off. On success it returns None.
    """
    _ensure_dir()
    _recover_stale_claims()
    log.info(
        "disk_queue: drain loop started (dir=%s interval=%.1fs max_bytes=%d)",
        QUEUE_DIR, DRAIN_INTERVAL_SECONDS, MAX_QUEUE_BYTES,
    )
    while True:
        try:
            await _drain_once(produce_fn)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.info("disk_queue: drain cycle failed: %s", exc)
        await asyncio.sleep(DRAIN_INTERVAL_SECONDS)


async def _drain_once(produce_fn) -> None:
    """One drain pass. Reads the oldest queue files, produces each line
    to Kafka, and rewrites the file with whatever didn't get through.

    Skips the current hour's file for this PID — that one is being
    written to by the ingest view and we don't want to race with it.

    Uses an atomic rename claim so 8 concurrent worker drain loops don't
    trample each other: the first worker to rename a `*.log` → `*.claimed-<pid>-<stamp>`
    wins. Others see FileNotFoundError and skip. On drain success the
    claimed file is unlinked; on partial drain it's renamed back to `.log`
    with the remaining lines.
    """
    current = _current_file()
    files = [p for p in _iter_log_files() if p != current]
    if not files:
        return

    claim_suffix = f".claimed-{os.getpid()}-{_STARTUP_STAMP}"

    for path in files:
        # Try to atomically claim the file. If another worker already
        # renamed it (or it was deleted), rename fails and we move on.
        claimed = path.with_suffix(path.suffix + claim_suffix)
        try:
            os.rename(path, claimed)
        except (FileNotFoundError, OSError):
            continue

        try:
            with open(claimed, "r", encoding="utf-8") as f:
                lines = f.readlines()
        except FileNotFoundError:
            continue

        if not lines:
            # Empty file — remove it
            try:
                claimed.unlink()
            except OSError:
                pass
            continue

        # Point `path` at the claimed filename for the rest of this drain
        # so failure handling (rewrite) uses the correct destination.
        path = claimed

        failed_idx: int | None = None
        produced = 0
        for i, raw in enumerate(lines):
            raw = raw.strip()
            if not raw:
                continue
            try:
                envelope = json.loads(raw)
            except Exception:  # noqa: BLE001
                log.info(
                    "disk_queue: dropping malformed line in %s (offset %d)",
                    path.name, i,
                )
                continue
            try:
                event_name = envelope.get("event_name", "")
                await produce_fn(event_name, raw.encode("utf-8"))
                produced += 1
            except Exception as exc:  # noqa: BLE001
                # Kafka isn't healthy — remember where we stopped and
                # rewrite the file so we replay from here next cycle.
                failed_idx = i
                log.info(
                    "disk_queue: drain paused at %s[%d]: %s",
                    path.name, i, exc,
                )
                break

        if failed_idx is None:
            # Full file drained — delete it
            try:
                path.unlink()
            except OSError:
                pass
            log.info(
                "disk_queue: drained %s (%d lines produced)",
                path.name, produced,
            )
        else:
            # Rewrite atomically with the remaining lines AND rename back
            # to a `.log` filename so other drain workers pick it up next
            # cycle (they skip our `.claimed-*` suffix).
            remaining = lines[failed_idx:]
            # Strip the ".claimed-<pid>-<stamp>" suffix to restore the
            # original `.log` path so other workers can claim it next time.
            restored_name = path.name
            if claim_suffix in restored_name:
                restored_name = restored_name.replace(claim_suffix, "")
            restored = path.with_name(restored_name)
            tmp_fd, tmp_name = tempfile.mkstemp(
                dir=str(QUEUE_DIR), prefix=".drain-", suffix=".tmp",
            )
            try:
                with os.fdopen(tmp_fd, "w", encoding="utf-8") as tmp_f:
                    tmp_f.writelines(remaining)
                # Atomically publish the remaining lines under the .log name.
                os.replace(tmp_name, restored)
                # Remove the now-obsolete claimed file.
                try:
                    path.unlink()
                except OSError:
                    pass
            except Exception:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
            log.info(
                "disk_queue: partial drain of %s: %d produced, %d remaining "
                "-> released as %s",
                path.name, produced, len(remaining), restored.name,
            )
            # Don't try subsequent files — Kafka isn't healthy right now.
            return
