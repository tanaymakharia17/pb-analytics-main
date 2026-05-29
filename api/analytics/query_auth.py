"""
Bearer-token authentication decorator for query-side endpoints.

Query endpoints (`/api/v1/panels/*`, `/api/v1/events/*`, `/api/v1/funnels/*`)
are used by the internal Streamlit UI and any other internal clients. This
decorator enforces `Authorization: Bearer <token>` on every call using the
same AppToken table as the ingest service.

In DEBUG mode, the DEV_BEARER_BYPASS_TOKEN env var (if set) is also accepted
so local `curl` / Streamlit can hit the API without configuring a token.
"""
import functools
import hashlib
import os
import time

from django.http import JsonResponse


_cache: dict[str, tuple[float, int | None]] = {}
# Align with auth_cache.FAIL_OPEN_TTL_SECONDS so one layer's TTL doesn't
# contradict the other when Postgres is flapping.
_CACHE_TTL = 300.0  # seconds

# Whitelisted bypass token (for local dev only). Must be explicitly set in
# the environment AND DEBUG must be True. If either condition is unmet the
# bypass is ignored entirely — no hardcoded default means no accidental
# backdoor if DEBUG leaks into a prod environment.
DEV_BYPASS_TOKEN = os.environ.get("DEV_QUERY_BYPASS_TOKEN") or None


def _hash(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()


def _lookup(plaintext: str) -> int | None:
    """Sync token lookup with small in-process cache. Returns AppToken.id or None."""
    h = _hash(plaintext)
    now = time.monotonic()
    cached = _cache.get(h)
    if cached is not None:
        cached_at, token_id = cached
        if now - cached_at < _CACHE_TTL:
            return token_id
    from analytics.models import AppToken
    try:
        token = AppToken.objects.filter(token_hash=h, is_active=True).first()
    except Exception:  # noqa: BLE001
        # Postgres down — for reads, fail CLOSED (don't let auth drift expose data)
        return None
    token_id = token.id if token else None
    _cache[h] = (now, token_id)
    return token_id


def require_token(view_fn):
    """Decorator: reject requests without a valid bearer token."""
    @functools.wraps(view_fn)
    def _wrapped(request, *args, **kwargs):
        from django.conf import settings

        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return JsonResponse({"error": "missing bearer"}, status=401)
        token = auth[7:].strip()

        # Dev bypass — only honored when DEBUG is True AND token matches env.
        if getattr(settings, "DEBUG", False) and DEV_BYPASS_TOKEN and token == DEV_BYPASS_TOKEN:
            return view_fn(request, *args, **kwargs)

        token_id = _lookup(token)
        if token_id is None:
            return JsonResponse({"error": "invalid token"}, status=401)
        return view_fn(request, *args, **kwargs)

    return _wrapped
