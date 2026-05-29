"""
Thin requests wrapper around django-query.

Reads the PB_API_BASE env var so Streamlit can switch between local and
AWS backends with a single env change. Sends a bearer token on every
request (PB_API_TOKEN env var, default = dev-load-gen-token for local).
"""
import os
from datetime import date, datetime
from typing import Any, Optional

import requests

API_BASE = os.environ.get("PB_API_BASE", "http://django-query:8001")
# Token resolution:
#   1. PB_API_TOKEN env var wins if set (prod deploys must set this)
#   2. Local dev convenience: use the seeded dev token only when PB_DEV
#      is explicitly true (not by default — avoids accidentally shipping
#      a working default token with a cloud build).
API_TOKEN = os.environ.get("PB_API_TOKEN") or (
    "dev-load-gen-token" if os.environ.get("PB_DEV", "").lower() in ("1", "true", "yes") else ""
)
# Funnel compute can take up to 30s on wide windows — set request timeout
# generously to avoid false UI timeouts when the server is still working.
DEFAULT_TIMEOUT = 40.0


class APIError(Exception):
    """Raised when the API returns a non-2xx response."""

    def __init__(self, status: int, body: Any):
        self.status = status
        self.body = body
        super().__init__(f"HTTP {status}: {body}")


def _request(method: str, path: str, **kwargs) -> Any:
    url = f"{API_BASE}{path}"
    kwargs.setdefault("timeout", DEFAULT_TIMEOUT)
    headers = kwargs.setdefault("headers", {})
    headers.setdefault("Authorization", f"Bearer {API_TOKEN}")
    response = requests.request(method, url, **kwargs)
    try:
        body = response.json()
    except ValueError:
        body = response.text
    if not (200 <= response.status_code < 300):
        raise APIError(response.status_code, body)
    return body


# ── Catalog ────────────────────────────────────────────────────────────────

def list_events(
    q: str = "",
    teams: Optional[list[str]] = None,
    sources: Optional[list[str]] = None,
    statuses: Optional[list[str]] = None,
    limit: int = 200,
    offset: int = 0,
) -> dict:
    params: list[tuple[str, str]] = []
    if q:
        params.append(("q", q))
    for t in teams or []:
        params.append(("team", t))
    for s in sources or []:
        params.append(("source", s))
    for st in statuses or []:
        params.append(("status", st))
    params.append(("limit", str(limit)))
    params.append(("offset", str(offset)))
    return _request("GET", "/api/v1/events", params=params)


def get_event(name: str) -> dict:
    return _request("GET", f"/api/v1/events/{name}")


def create_event(payload: dict) -> dict:
    return _request("POST", "/api/v1/events", json=payload)


def deprecate_event(name: str) -> dict:
    return _request("DELETE", f"/api/v1/events/{name}")


def list_teams() -> list[str]:
    body = _request("GET", "/api/v1/teams")
    return body.get("teams", [])


# ── Saved funnels (CRUD) ───────────────────────────────────────────────────

def list_funnels() -> dict:
    return _request("GET", "/api/v1/funnels")


def get_funnel(pk: int) -> dict:
    return _request("GET", f"/api/v1/funnels/{pk}")


def create_funnel(payload: dict) -> dict:
    return _request("POST", "/api/v1/funnels", json=payload)


def update_funnel(pk: int, payload: dict) -> dict:
    return _request("PUT", f"/api/v1/funnels/{pk}", json=payload)


def delete_funnel(pk: int) -> dict:
    return _request("DELETE", f"/api/v1/funnels/{pk}")


# ── Panels ─────────────────────────────────────────────────────────────────

def _iso_date(value) -> str:
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y-%m-%d")
    return str(value)


def get_overview(countries: list[str], from_date, to_date) -> dict:
    params: list[tuple[str, str]] = []
    for c in countries:
        params.append(("country", c))
    params.append(("from", _iso_date(from_date)))
    params.append(("to", _iso_date(to_date)))
    return _request("GET", "/api/v1/panels/overview", params=params)


def get_trend(event_names: list[str], countries: list[str], from_date, to_date) -> dict:
    params: list[tuple[str, str]] = []
    for n in event_names:
        params.append(("event_names", n))
    for c in countries:
        params.append(("country", c))
    params.append(("from", _iso_date(from_date)))
    params.append(("to", _iso_date(to_date)))
    return _request("GET", "/api/v1/panels/trend", params=params)


def compute_funnel(
    steps: list[str],
    countries: list[str],
    from_date,
    to_date,
    window_days: int,
) -> dict:
    return _request(
        "POST",
        "/api/v1/panels/funnel",
        json={
            "steps": steps,
            "countries": countries,
            "from": _iso_date(from_date),
            "to": _iso_date(to_date),
            "window_days": window_days,
        },
    )


# ── Health ─────────────────────────────────────────────────────────────────

def healthz() -> dict:
    return _request("GET", "/healthz")
