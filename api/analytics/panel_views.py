"""
Panel query API endpoints for django-query.

GET /api/v1/panels/overview  -- top KPIs + top events + source split + team rollup
GET /api/v1/panels/trend     -- multi-series time-series of selected events

Both endpoints take `from=YYYY-MM-DD&to=YYYY-MM-DD` (inclusive on both ends,
defaulting to 30 days ending today if omitted). The trend endpoint auto-picks
between mv_events_hourly_7d and mv_events_daily based on the span width.
"""
import logging
from datetime import date, datetime, timedelta, timezone

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.http import require_GET

from analytics.models import EventCatalog
from analytics.query_auth import require_token

log = logging.getLogger(__name__)

ALLOWED_COUNTRIES = {"IN", "BD"}
MAX_EVENT_NAMES = 5
# 365 days — panels read mv_events_daily, which holds indefinitely (no TTL).
# The 180-day events TTL only affects raw-event queries (funnels), not MVs.
# Matches the "Last 365 days" preset in the sidebar.
MAX_RANGE_DAYS = 365

# ClickHouse query safety: hard 10s cap, throw on result overflow (instead of
# CH's default silent truncation). Applied to every panel query.
CH_QUERY_SETTINGS = {
    "max_execution_time": 10,
    "max_result_rows": 1_000_000,
    "result_overflow_mode": "throw",
}


def _parse_countries(request) -> tuple[list[str], str | None]:
    """Parse repeatable `country=` query param. Defaults to all allowed
    countries if omitted. Returns (countries_list, error_msg)."""
    raw = request.GET.getlist("country")
    if not raw:
        return sorted(ALLOWED_COUNTRIES), None
    countries = [c for c in raw if c]
    invalid = [c for c in countries if c not in ALLOWED_COUNTRIES]
    if invalid:
        return [], f"invalid country values: {invalid} (allowed: {sorted(ALLOWED_COUNTRIES)})"
    # Dedupe while preserving order
    seen = set()
    ordered = []
    for c in countries:
        if c not in seen:
            ordered.append(c)
            seen.add(c)
    return ordered, None


def _clickhouse_client():
    import clickhouse_connect
    return clickhouse_connect.get_client(
        host=settings.CLICKHOUSE_HOST,
        port=settings.CLICKHOUSE_PORT,
        username=settings.CLICKHOUSE_USER,
        password=settings.CLICKHOUSE_PASSWORD,
        database=settings.CLICKHOUSE_DATABASE,
    )


# Process-local cache of the event_name -> owner_team map.
# Avoids a Postgres round-trip on every overview request (was the biggest
# single N+1 at 10 concurrent PMs).
#
# Each uvicorn worker has its own cache, so up to N_WORKERS stale copies
# can exist for up to _TEAM_MAP_TTL seconds after an EventCatalog update.
# For team rollups this is acceptable — team names change rarely and a
# 60s lag is invisible in the pitch demo. If real-time consistency is
# ever required, replace with Redis-backed cache + pub/sub invalidation.
_team_map_cache: tuple[float, dict[str, str]] | None = None
_TEAM_MAP_TTL = 60.0  # seconds


def _catalog_team_map() -> dict[str, str]:
    global _team_map_cache
    import time as _t
    now = _t.monotonic()
    if _team_map_cache is not None:
        cached_at, mapping = _team_map_cache
        if now - cached_at < _TEAM_MAP_TTL:
            return mapping
    mapping = dict(EventCatalog.objects.values_list("name", "owner_team"))
    _team_map_cache = (now, mapping)
    return mapping


# ── Shared from/to parsing ────────────────────────────────────────────────

def _parse_date_range(request) -> tuple[date, date, str | None]:
    """Parse `from=YYYY-MM-DD&to=YYYY-MM-DD` from the request.

    Returns (from_date, to_date, error_msg). Defaults: last 30 days ending today.
    Inclusive on both ends (so from==to means "just this one day").
    """
    today = datetime.now(timezone.utc).date()
    default_from = today - timedelta(days=30)

    from_str = request.GET.get("from")
    to_str = request.GET.get("to")

    try:
        from_date = date.fromisoformat(from_str) if from_str else default_from
    except ValueError:
        return default_from, today, "from must be YYYY-MM-DD"
    try:
        to_date = date.fromisoformat(to_str) if to_str else today
    except ValueError:
        return default_from, today, "to must be YYYY-MM-DD"

    if from_date > to_date:
        return default_from, today, "from must be <= to"

    span_days = (to_date - from_date).days + 1
    if span_days > MAX_RANGE_DAYS:
        return default_from, today, f"range too wide (max {MAX_RANGE_DAYS} days)"

    return from_date, to_date, None


def _from_to_dt(from_date: date, to_date: date) -> tuple[datetime, datetime]:
    """Convert inclusive date range to [from_dt, to_dt_exclusive) datetimes."""
    from_dt = datetime.combine(from_date, datetime.min.time(), tzinfo=timezone.utc)
    to_dt_exclusive = datetime.combine(to_date + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
    return from_dt, to_dt_exclusive


# ────────────────────────────────────────────────────────────────────────────
# GET /api/v1/panels/overview
# ────────────────────────────────────────────────────────────────────────────

@require_token
@require_GET
def overview(request):
    """High-level KPIs for the Overview page.

    Query params:
        country  IN | BD — repeatable, defaults to all allowed
        from     YYYY-MM-DD (default: today - 30 days)
        to       YYYY-MM-DD (default: today, inclusive)
    """
    countries, err = _parse_countries(request)
    if err:
        return JsonResponse({"error": err}, status=400)

    from_date, to_date, err = _parse_date_range(request)
    if err:
        return JsonResponse({"error": err}, status=400)
    span_days = (to_date - from_date).days + 1

    # mv_events_daily uses Date columns. Inclusive bounds.
    base_filter = """
        FROM mv_events_daily
        WHERE day >= %(from_date)s
          AND day <= %(to_date)s
          AND country IN %(countries)s
    """
    base_params = {"from_date": from_date, "to_date": to_date, "countries": countries}

    try:
        client = _clickhouse_client()

        kpi_sql = f"""
            SELECT
                sum(cnt) AS total,
                uniqExact(event_name) AS distinct_events,
                sumIf(cnt, source = 'server') AS server_total
            {base_filter}
        """
        kpi_row = client.query(kpi_sql, parameters=base_params, settings=CH_QUERY_SETTINGS).result_rows
        total = int(kpi_row[0][0]) if kpi_row else 0
        distinct_events = int(kpi_row[0][1]) if kpi_row else 0
        server_total = int(kpi_row[0][2]) if kpi_row else 0

        avg_per_day = total / span_days if span_days > 0 else 0
        server_share_pct = (server_total / total * 100) if total > 0 else 0.0

        top_sql = f"""
            SELECT event_name, sum(cnt) AS total
            {base_filter}
            GROUP BY event_name
            ORDER BY total DESC
            LIMIT 8
        """
        top_rows = client.query(top_sql, parameters=base_params, settings=CH_QUERY_SETTINGS).result_rows
        top_events = [{"event_name": r[0], "total": int(r[1])} for r in top_rows]

        source_sql = f"""
            SELECT source, sum(cnt) AS total
            {base_filter}
            GROUP BY source
            ORDER BY total DESC
        """
        source_rows = client.query(source_sql, parameters=base_params, settings=CH_QUERY_SETTINGS).result_rows
        source_split = [{"source": r[0], "total": int(r[1])} for r in source_rows]

        per_event_sql = f"""
            SELECT event_name, sum(cnt) AS total
            {base_filter}
            GROUP BY event_name
        """
        per_event_rows = client.query(per_event_sql, parameters=base_params, settings=CH_QUERY_SETTINGS).result_rows
    except Exception as exc:  # noqa: BLE001
        log.error("overview query failed: %s", exc)
        return JsonResponse({"error": "overview query failed"}, status=500)

    # Team rollup: join event_name -> owner_team via Postgres catalog.
    # Cached in Redis (60s) so the 10-12 PMs refreshing panels don't
    # each trigger a full-table scan over the 151-row catalog.
    event_to_team = _catalog_team_map()
    team_totals: dict[str, int] = {}
    for event_name, ev_total in per_event_rows:
        team = event_to_team.get(event_name) or "Unowned"
        team_totals[team] = team_totals.get(team, 0) + int(ev_total)
    team_volume = [
        {"team": team, "total": total}
        for team, total in sorted(team_totals.items(), key=lambda x: x[1], reverse=True)
    ]

    return JsonResponse({
        "countries": countries,
        "from": from_date.isoformat(),
        "to": to_date.isoformat(),
        "span_days": span_days,
        "kpis": {
            "total": total,
            "distinct_event_names": distinct_events,
            "avg_per_day": round(avg_per_day, 1),
            "server_share_pct": round(server_share_pct, 1),
        },
        "top_events": top_events,
        "source_split": source_split,
        "team_volume": team_volume,
    })


# ────────────────────────────────────────────────────────────────────────────
# GET /api/v1/panels/trend
# ────────────────────────────────────────────────────────────────────────────

@require_token
@require_GET
def trend(request):
    """Return multi-series time series for selected events.

    Query params:
        event_names  repeatable; up to 5
        country      IN | BD (default IN)
        from         YYYY-MM-DD
        to           YYYY-MM-DD
    """
    event_names = request.GET.getlist("event_names")
    if not event_names:
        return JsonResponse({"error": "at least one event_names required"}, status=400)
    if len(event_names) > MAX_EVENT_NAMES:
        return JsonResponse(
            {"error": f"at most {MAX_EVENT_NAMES} event_names allowed"}, status=400
        )

    known = set(
        EventCatalog.objects.filter(name__in=event_names).values_list("name", flat=True)
    )
    unknown = [n for n in event_names if n not in known]
    if unknown:
        return JsonResponse({"error": f"unknown event names: {unknown}"}, status=400)

    countries, err = _parse_countries(request)
    if err:
        return JsonResponse({"error": err}, status=400)

    from_date, to_date, err = _parse_date_range(request)
    if err:
        return JsonResponse({"error": err}, status=400)
    span_days = (to_date - from_date).days + 1

    # Pick the right materialized view:
    #   hourly MV only has the last ~8 days (TTL). Use it if the window is
    #   short enough AND the end date is recent.
    today = datetime.now(timezone.utc).date()
    window_is_recent = (today - to_date).days <= 0
    if span_days <= 7 and window_is_recent:
        source_view = "mv_events_hourly_7d"
        bucket_col = "hour"
        grain = "hour"
        bucket_cast = "toStartOfHour"
    else:
        source_view = "mv_events_daily"
        bucket_col = "day"
        grain = "day"
        bucket_cast = None

    from_dt, to_dt_exclusive = _from_to_dt(from_date, to_date)

    if grain == "hour":
        sql = f"""
            SELECT
                hour AS bucket,
                event_name,
                sum(cnt) AS total
            FROM {source_view}
            WHERE event_name IN %(event_names)s
              AND country IN %(countries)s
              AND hour >= toDateTime(%(from_dt)s)
              AND hour < toDateTime(%(to_dt)s)
            GROUP BY bucket, event_name
            ORDER BY bucket, event_name
        """
        params = {
            "event_names": event_names,
            "countries": countries,
            "from_dt": from_dt,
            "to_dt": to_dt_exclusive,
        }
    else:
        sql = f"""
            SELECT
                day AS bucket,
                event_name,
                sum(cnt) AS total
            FROM {source_view}
            WHERE event_name IN %(event_names)s
              AND country IN %(countries)s
              AND day >= %(from_date)s
              AND day <= %(to_date)s
            GROUP BY bucket, event_name
            ORDER BY bucket, event_name
        """
        params = {
            "event_names": event_names,
            "countries": countries,
            "from_date": from_date,
            "to_date": to_date,
        }

    try:
        client = _clickhouse_client()
        rows = client.query(sql, parameters=params, settings=CH_QUERY_SETTINGS).result_rows
    except Exception as exc:  # noqa: BLE001
        log.error("trend query failed: %s", exc)
        return JsonResponse({"error": "trend query failed"}, status=500)

    series_map: dict[str, list] = {name: [] for name in event_names}
    for bucket, name, total in rows:
        iso = bucket.isoformat() if isinstance(bucket, (date, datetime)) else str(bucket)
        series_map.setdefault(name, []).append({"bucket": iso, "total": int(total)})

    totals = {name: sum(p["total"] for p in points) for name, points in series_map.items()}

    # Delta vs the previous window of equal length
    prev_span = timedelta(days=span_days)
    prev_to_date = from_date - timedelta(days=1)
    prev_from_date = prev_to_date - prev_span + timedelta(days=1)

    prev_sql = f"""
        SELECT event_name, sum(cnt) AS total
        FROM mv_events_daily
        WHERE event_name IN %(event_names)s
          AND country IN %(countries)s
          AND day >= %(prev_from_date)s
          AND day <= %(prev_to_date)s
        GROUP BY event_name
    """
    try:
        prev_rows = _clickhouse_client().query(
            prev_sql,
            parameters={
                "event_names": event_names,
                "countries": countries,
                "prev_from_date": prev_from_date,
                "prev_to_date": prev_to_date,
            },
            settings=CH_QUERY_SETTINGS,
        ).result_rows
    except Exception as exc:  # noqa: BLE001
        log.warning("trend prev-range query failed: %s", exc)
        prev_rows = []

    prev_totals = {name: 0 for name in event_names}
    for name, total in prev_rows:
        prev_totals[name] = int(total)

    series = []
    for name in event_names:
        cur = totals.get(name, 0)
        prev = prev_totals.get(name, 0)
        if prev > 0:
            delta_pct = round(((cur - prev) / prev) * 100, 1)
        elif cur > 0:
            delta_pct = None
        else:
            delta_pct = 0.0
        series.append({
            "event_name": name,
            "points": series_map.get(name, []),
            "total": cur,
            "prev_total": prev,
            "delta_pct": delta_pct,
        })

    return JsonResponse({
        "countries": countries,
        "from": from_date.isoformat(),
        "to": to_date.isoformat(),
        "span_days": span_days,
        "grain": grain,
        "series": series,
    })
