"""
Process-local cache for AppToken validation — with fail-open behavior
when Postgres is unreachable.

Normal path: first request per worker per token hits Postgres. Every
subsequent auth check is purely in-memory. At 10k req/sec with one dev
token, that's one Postgres roundtrip per uvicorn worker for the entire
load test.

Fail-open path: if Postgres errors during the lookup, we look up the
token hash in a long-lived "recently seen" set. If we've seen the token
validate in the last FAIL_OPEN_TTL_SECONDS, we accept it anyway.

The tradeoff: a token that was revoked right before Postgres went down
will remain accepted until FAIL_OPEN_TTL_SECONDS elapses. For a pilot
setup that's the right call — availability > instantaneous revocation.
"""
import asyncio
import hashlib
import logging
import time

log = logging.getLogger(__name__)

CACHE_TTL_SECONDS = 60.0
# Tokens seen valid within this window are still accepted during a
# Postgres outage. 5 minutes is a good balance — rides out a typical
# Postgres restart / failover, but revoked tokens go dark quickly.
FAIL_OPEN_TTL_SECONDS = 300.0

# token_hash -> (last_checked_monotonic, token_id_or_None)
_cache: dict[str, tuple[float, int | None]] = {}
# token_hash -> (last_validated_wallclock, token_id) for fail-open only.
# Only populated with valid (non-None) lookups.
_recently_seen: dict[str, tuple[float, int]] = {}
_cache_lock = asyncio.Lock()


def hash_token(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()


async def lookup_token(plaintext: str) -> int | None:
    """Return AppToken.id for a valid plaintext token, or None.

    On Postgres errors, falls back to the recently-seen set so ingest
    stays available during a DB hiccup.
    """
    token_hash = hash_token(plaintext)
    now = time.monotonic()

    cached = _cache.get(token_hash)
    if cached is not None:
        cached_at, token_id = cached
        if now - cached_at < CACHE_TTL_SECONDS:
            return token_id

    # Cache miss — hit DB once
    from analytics.models import AppToken
    try:
        token = await AppToken.objects.filter(
            token_hash=token_hash, is_active=True
        ).afirst()
    except Exception as exc:  # noqa: BLE001
        # Postgres is unreachable or slow. Fail open if we've seen this
        # token recently; otherwise fail closed.
        wall_now = time.time()
        recent = _recently_seen.get(token_hash)
        if recent is not None:
            last_seen_wall, token_id = recent
            if wall_now - last_seen_wall < FAIL_OPEN_TTL_SECONDS:
                log.warning(
                    "auth: postgres unreachable (%s), fail-open for recently-seen token",
                    exc,
                )
                return token_id
        log.error("auth: postgres unreachable and token not seen recently: %s", exc)
        return None

    token_id = token.id if token else None
    _cache[token_hash] = (now, token_id)
    if token_id is not None:
        _recently_seen[token_hash] = (time.time(), token_id)
    return token_id
