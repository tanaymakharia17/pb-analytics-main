"""
Funnel CRUD + compute endpoints for django-query.

GET    /api/v1/funnels                  list saved funnels
POST   /api/v1/funnels                  create new funnel
GET    /api/v1/funnels/<id>             get one funnel
PUT    /api/v1/funnels/<id>             update funnel
DELETE /api/v1/funnels/<id>             delete funnel
POST   /api/v1/panels/funnel            compute funnel results

The compute endpoint runs ClickHouse's windowFunnel() against the raw
events table. windowFunnel() is the right tool for ordered step conversion:
each user gets a level number (0 = none, 1 = step 1 only, ..., N = all N
steps in order), then we count users at each level and convert to cumulative
counts per step.

No auth middleware (intentional for now -- Session 5 adds SSO).
"""
import json
import logging
from datetime import date, datetime, timedelta, timezone

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

from analytics.models import EventCatalog, SavedFunnel
from analytics.query_auth import require_token

log = logging.getLogger(__name__)

MIN_STEPS = 2
MAX_STEPS = 8
MIN_WINDOW_DAYS = 1
MAX_WINDOW_DAYS = 90
# Cap the funnel compute range tighter than the panel range. The funnel
# scans raw events (not the daily rollup MV), so a 400-day scan at
# 10k events/sec would touch hundreds of millions of rows. 90 days is
# a reasonable upper bound that fits within our ClickHouse 180-day TTL.
MAX_RANGE_DAYS = 90
ALLOWED_COUNTRIES = {"IN", "BD"}


def _clickhouse_client():
    import clickhouse_connect
    return clickhouse_connect.get_client(
        host=settings.CLICKHOUSE_HOST,
        port=settings.CLICKHOUSE_PORT,
        username=settings.CLICKHOUSE_USER,
        password=settings.CLICKHOUSE_PASSWORD,
        database=settings.CLICKHOUSE_DATABASE,
    )


def _serialize_funnel(funnel: SavedFunnel) -> dict:
    return {
        "id": funnel.id,
        "name": funnel.name,
        "description": funnel.description,
        "steps": funnel.steps,
        "window_days": funnel.window_days,
        "created_at": funnel.created_at.isoformat() if funnel.created_at else None,
        "updated_at": funnel.updated_at.isoformat() if funnel.updated_at else None,
    }


def _validate_funnel_payload(body: dict) -> tuple[dict | None, list[str]]:
    """Return (cleaned_payload, errors)."""
    errors = []
    name = (body.get("name") or "").strip()
    description = (body.get("description") or "").strip()
    steps = body.get("steps")
    window_days = body.get("window_days", 7)

    if not name:
        errors.append("name is required")
    if not isinstance(steps, list):
        errors.append("steps must be a list of event names")
        return None, errors
    if len(steps) < MIN_STEPS:
        errors.append(f"funnel must have at least {MIN_STEPS} steps")
    if len(steps) > MAX_STEPS:
        errors.append(f"funnel must have at most {MAX_STEPS} steps")

    cleaned_steps = [str(s).strip() for s in steps if str(s).strip()]
    if len(cleaned_steps) != len(steps):
        errors.append("step names cannot be empty")

    # Duplicate steps break windowFunnel() math — reject them explicitly
    # with a clear error rather than silently accepting and producing
    # off-by-one counts.
    if len(cleaned_steps) != len(set(cleaned_steps)):
        dupes = [s for s in cleaned_steps if cleaned_steps.count(s) > 1]
        errors.append(f"duplicate step names not allowed: {sorted(set(dupes))}")

    # All steps must exist in the catalog
    if cleaned_steps:
        known = set(
            EventCatalog.objects.filter(name__in=cleaned_steps).values_list("name", flat=True)
        )
        unknown = [s for s in cleaned_steps if s not in known]
        if unknown:
            errors.append(f"unknown event names: {unknown}")

    try:
        window_days = int(window_days)
        if window_days < MIN_WINDOW_DAYS or window_days > MAX_WINDOW_DAYS:
            errors.append(f"window_days must be between {MIN_WINDOW_DAYS} and {MAX_WINDOW_DAYS}")
    except (TypeError, ValueError):
        errors.append("window_days must be an integer")

    if errors:
        return None, errors

    return {
        "name": name,
        "description": description,
        "steps": cleaned_steps,
        "window_days": window_days,
    }, []


# ────────────────────────────────────────────────────────────────────────────
# /api/v1/funnels  —  GET (list) | POST (create)
# ────────────────────────────────────────────────────────────────────────────

@require_token
@csrf_exempt
def funnels_collection(request):
    if request.method == "GET":
        return _list_funnels(request)
    if request.method == "POST":
        return _create_funnel(request)
    return JsonResponse({"error": f"method {request.method} not allowed"}, status=405)


def _list_funnels(_request):
    funnels = SavedFunnel.objects.all()
    return JsonResponse({
        "funnels": [_serialize_funnel(f) for f in funnels],
        "total": funnels.count(),
    })


def _create_funnel(request):
    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "invalid json body"}, status=400)
    if not isinstance(body, dict):
        return JsonResponse({"error": "body must be an object"}, status=400)

    cleaned, errors = _validate_funnel_payload(body)
    if errors:
        return JsonResponse({"errors": errors}, status=400)

    if SavedFunnel.objects.filter(name=cleaned["name"]).exists():
        return JsonResponse(
            {"errors": [f"a funnel named '{cleaned['name']}' already exists"]},
            status=409,
        )

    funnel = SavedFunnel.objects.create(**cleaned)
    log.info("created funnel: %s (id=%s)", funnel.name, funnel.id)
    return JsonResponse(_serialize_funnel(funnel), status=201)


# ────────────────────────────────────────────────────────────────────────────
# /api/v1/funnels/<id>  —  GET (detail) | PUT (update) | DELETE
# ────────────────────────────────────────────────────────────────────────────

@require_token
@csrf_exempt
def funnel_resource(request, pk: int):
    try:
        funnel = SavedFunnel.objects.get(pk=pk)
    except SavedFunnel.DoesNotExist:
        return JsonResponse({"error": f"funnel {pk} not found"}, status=404)

    if request.method == "GET":
        return JsonResponse(_serialize_funnel(funnel))
    if request.method == "PUT":
        return _update_funnel(request, funnel)
    if request.method == "DELETE":
        funnel_name = funnel.name
        funnel.delete()
        log.info("deleted funnel: %s (id=%s)", funnel_name, pk)
        return JsonResponse({"deleted": True, "id": pk}, status=200)

    return JsonResponse({"error": f"method {request.method} not allowed"}, status=405)


def _update_funnel(request, funnel: SavedFunnel):
    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "invalid json body"}, status=400)

    cleaned, errors = _validate_funnel_payload(body)
    if errors:
        return JsonResponse({"errors": errors}, status=400)

    # Name uniqueness check (allow keeping the same name)
    if cleaned["name"] != funnel.name:
        if SavedFunnel.objects.filter(name=cleaned["name"]).exists():
            return JsonResponse(
                {"errors": [f"a funnel named '{cleaned['name']}' already exists"]},
                status=409,
            )

    funnel.name = cleaned["name"]
    funnel.description = cleaned["description"]
    funnel.steps = cleaned["steps"]
    funnel.window_days = cleaned["window_days"]
    funnel.save()
    log.info("updated funnel: %s (id=%s)", funnel.name, funnel.id)
    return JsonResponse(_serialize_funnel(funnel))


# ────────────────────────────────────────────────────────────────────────────
# POST /api/v1/panels/funnel  —  compute funnel results
# ────────────────────────────────────────────────────────────────────────────

@require_token
@csrf_exempt
def compute_funnel(request):
    if request.method != "POST":
        return JsonResponse({"error": f"method {request.method} not allowed"}, status=405)

    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "invalid json body"}, status=400)

    steps = body.get("steps") or []
    if not isinstance(steps, list) or len(steps) < MIN_STEPS:
        return JsonResponse({"error": f"need at least {MIN_STEPS} steps"}, status=400)
    if len(steps) > MAX_STEPS:
        return JsonResponse({"error": f"max {MAX_STEPS} steps"}, status=400)
    if len(steps) != len(set(steps)):
        dupes = [s for s in steps if steps.count(s) > 1]
        return JsonResponse(
            {"error": f"duplicate steps not allowed: {sorted(set(dupes))}"},
            status=400,
        )

    # Accept either legacy "country" (string) or new "countries" (list of strings)
    raw_countries = body.get("countries")
    if raw_countries is None:
        legacy = body.get("country")
        raw_countries = [legacy] if legacy else list(ALLOWED_COUNTRIES)
    if not isinstance(raw_countries, list) or not raw_countries:
        return JsonResponse({"error": "countries must be a non-empty list"}, status=400)
    invalid = [c for c in raw_countries if c not in ALLOWED_COUNTRIES]
    if invalid:
        return JsonResponse(
            {"error": f"invalid country values: {invalid} (allowed: {sorted(ALLOWED_COUNTRIES)})"},
            status=400,
        )
    # Dedupe, preserve order
    seen = set()
    countries: list[str] = []
    for c in raw_countries:
        if c not in seen:
            countries.append(c)
            seen.add(c)

    today = datetime.now(timezone.utc).date()
    default_from = today - timedelta(days=30)

    try:
        from_date = date.fromisoformat(body["from"]) if body.get("from") else default_from
    except (ValueError, TypeError):
        return JsonResponse({"error": "from must be YYYY-MM-DD"}, status=400)
    try:
        to_date = date.fromisoformat(body["to"]) if body.get("to") else today
    except (ValueError, TypeError):
        return JsonResponse({"error": "to must be YYYY-MM-DD"}, status=400)

    if from_date > to_date:
        return JsonResponse({"error": "from must be <= to"}, status=400)
    span_days = (to_date - from_date).days + 1
    if span_days > MAX_RANGE_DAYS:
        return JsonResponse(
            {"error": f"range too wide (max {MAX_RANGE_DAYS} days)"}, status=400
        )

    try:
        window_days = int(body.get("window_days", 7))
    except (TypeError, ValueError):
        return JsonResponse({"error": "window_days must be an integer"}, status=400)
    if window_days < MIN_WINDOW_DAYS or window_days > MAX_WINDOW_DAYS:
        return JsonResponse({"error": f"window_days must be {MIN_WINDOW_DAYS}..{MAX_WINDOW_DAYS}"}, status=400)

    # Validate step names against catalog
    known = set(
        EventCatalog.objects.filter(name__in=steps).values_list("name", flat=True)
    )
    unknown = [s for s in steps if s not in known]
    if unknown:
        return JsonResponse({"error": f"unknown step events: {unknown}"}, status=400)

    from_dt = datetime.combine(from_date, datetime.min.time(), tzinfo=timezone.utc)
    to_dt_exclusive = datetime.combine(
        to_date + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc
    )
    window_seconds = window_days * 86400

    # windowFunnel takes a list of conditions; each condition is a SQL
    # expression that evaluates per-row to true/false. We build them as
    # `event_name = 'step_n'` clauses and use parameter binding for safety.
    step_conditions = ", ".join(
        [f"event_name = %(step_{i})s" for i in range(len(steps))]
    )
    step_params = {f"step_{i}": s for i, s in enumerate(steps)}

    # windowFunnel() requires DateTime (seconds), not DateTime64. Cast it.
    sql = f"""
        SELECT
            level,
            count() AS users
        FROM (
            SELECT
                user_id,
                windowFunnel({window_seconds})(
                    toDateTime(occurred_at),
                    {step_conditions}
                ) AS level
            FROM events
            WHERE country IN %(countries)s
              AND occurred_at >= %(from_dt)s
              AND occurred_at < %(to_dt)s
              AND user_id != ''
              AND event_name IN %(steps)s
            GROUP BY user_id
        )
        GROUP BY level
        ORDER BY level
    """
    params = {
        **step_params,
        "countries": countries,
        "from_dt": from_dt,
        "to_dt": to_dt_exclusive,
        "steps": steps,
    }

    try:
        client = _clickhouse_client()
        # Funnel queries scan raw events; allow 30s vs the 10s panel cap,
        # and throw on overflow so truncation isn't silent.
        rows = client.query(sql, parameters=params, settings={
            "max_execution_time": 30,
            "max_result_rows": 1_000_000,
            "result_overflow_mode": "throw",
        }).result_rows
    except Exception as exc:  # noqa: BLE001
        # Log the real exception server-side; return a generic message to
        # the client. The previous f"funnel query failed: {exc}" pattern
        # leaked SQL fragments, column names, and ClickHouse version info
        # to anyone who could probe the endpoint.
        log.error("funnel query failed: %s", exc)
        return JsonResponse({"error": "funnel query failed"}, status=500)

    # Convert level counts to cumulative step counts.
    # Level 0 = users who didn't even reach step 1 (excluded from funnel).
    # Level k = users who reached exactly step k but not step k+1.
    # Step counts are cumulative: step k count = sum(level >= k).
    level_counts = {int(level): int(users) for level, users in rows}
    n_steps = len(steps)

    step_results = []
    cumulative_total = 0
    for k in range(n_steps, 0, -1):
        cumulative_total += level_counts.get(k, 0)
        step_results.append({
            "step_index": k,  # 1-based
            "event_name": steps[k - 1],
            "users": cumulative_total,
        })
    step_results.reverse()  # now in step 1 → step N order

    # Compute conversion rates per step
    if step_results and step_results[0]["users"] > 0:
        first_count = step_results[0]["users"]
    else:
        first_count = 0

    for i, sr in enumerate(step_results):
        if i == 0:
            sr["conversion_from_prev"] = 1.0
            sr["conversion_from_first"] = 1.0
            sr["drop_off_from_prev"] = 0
        else:
            prev_count = step_results[i - 1]["users"]
            sr["conversion_from_prev"] = (sr["users"] / prev_count) if prev_count > 0 else 0.0
            sr["conversion_from_first"] = (sr["users"] / first_count) if first_count > 0 else 0.0
            sr["drop_off_from_prev"] = max(0, prev_count - sr["users"])

    overall_conversion = (
        step_results[-1]["users"] / first_count if first_count > 0 else 0.0
    )

    return JsonResponse({
        "countries": countries,
        "from": from_date.isoformat(),
        "to": to_date.isoformat(),
        "span_days": span_days,
        "window_days": window_days,
        "step_count": n_steps,
        "steps": step_results,
        "first_step_users": first_count,
        "last_step_users": step_results[-1]["users"] if step_results else 0,
        "overall_conversion": round(overall_conversion, 4),
    })
