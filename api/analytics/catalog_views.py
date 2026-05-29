"""
Catalog query API endpoints for django-query.

GET    /api/v1/events                  list with filters
POST   /api/v1/events                  create new event (validates name + schema)
GET    /api/v1/events/<name>           detail
DELETE /api/v1/events/<name>           soft delete -> status='deprecated'
GET    /api/v1/teams                   distinct owner_team values

Two view functions dispatch by HTTP method:
- events_collection  →  GET (list) | POST (create)
- event_resource     →  GET (detail) | DELETE (deprecate)

No auth middleware on these endpoints (intentional for now — Session 5 adds SSO).
"""
import json
import logging
import re

from django.db.models import Q
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET

from analytics.models import EventCatalog, EventSchema
from analytics.query_auth import require_token

log = logging.getLogger(__name__)

EVENT_NAME_REGEX = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
ALLOWED_SOURCES = {"server", "client"}
ALLOWED_STATUSES = {"planned", "active", "deprecated"}


def _serialize_event(entry: EventCatalog, include_schema: bool = False) -> dict:
    out = {
        "name": entry.name,
        "description": entry.description,
        "source": entry.source,
        "owner_team": entry.owner_team,
        "tags": [t for t in (entry.tags or "").split(",") if t.strip()],
        "status": entry.status,
        "sample_payload": entry.sample_payload,
        "created_at": entry.created_at.isoformat() if entry.created_at else None,
        "updated_at": entry.updated_at.isoformat() if entry.updated_at else None,
    }
    if include_schema:
        latest_schema = EventSchema.objects.filter(
            event=entry, is_active=True
        ).order_by("-version").first()
        if latest_schema:
            out["schema"] = {
                "version": latest_schema.version,
                "json_schema": latest_schema.json_schema,
            }
        else:
            out["schema"] = None
    return out


# ────────────────────────────────────────────────────────────────────────────
# /api/v1/events  —  GET (list) | POST (create)
# ────────────────────────────────────────────────────────────────────────────

@require_token
@csrf_exempt
def events_collection(request):
    if request.method == "GET":
        return _list_events(request)
    if request.method == "POST":
        return _create_event(request)
    return JsonResponse({"error": f"method {request.method} not allowed"}, status=405)


# ────────────────────────────────────────────────────────────────────────────
# /api/v1/events/<name>  —  GET (detail) | DELETE (deprecate)
# ────────────────────────────────────────────────────────────────────────────

@require_token
@csrf_exempt
def event_resource(request, name: str):
    if request.method == "GET":
        return _event_detail(request, name)
    if request.method == "DELETE":
        return _deprecate_event(request, name)
    return JsonResponse({"error": f"method {request.method} not allowed"}, status=405)


# ────────────────────────────────────────────────────────────────────────────
# GET /api/v1/events  (internal)
# ────────────────────────────────────────────────────────────────────────────

def _list_events(request):
    """List catalog with filters.

    Query params:
        q          search query (substring match on name + description)
        team       owner team (repeatable for OR)
        source     server | client (repeatable for OR)
        status     planned | active | deprecated (repeatable for OR; default: active)
        limit      default 200, max 500
        offset     default 0
    """
    qs = EventCatalog.objects.all()

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(description__icontains=q))

    teams = request.GET.getlist("team")
    if teams:
        qs = qs.filter(owner_team__in=teams)

    sources = request.GET.getlist("source")
    if sources:
        sources = [s for s in sources if s in ALLOWED_SOURCES]
        if sources:
            qs = qs.filter(source__in=sources)

    # If the caller supplies one or more status= params, filter to those.
    # If they supply none, return every status (active + deprecated + planned)
    # — the frontend does its own narrowing via the filter bar.
    statuses = request.GET.getlist("status")
    if statuses:
        statuses = [s for s in statuses if s in ALLOWED_STATUSES]
        if statuses:
            qs = qs.filter(status__in=statuses)

    try:
        limit = min(int(request.GET.get("limit", "200")), 500)
        offset = int(request.GET.get("offset", "0"))
    except ValueError:
        return JsonResponse({"error": "limit/offset must be integers"}, status=400)

    total = qs.count()
    events = [_serialize_event(e) for e in qs[offset : offset + limit]]

    return JsonResponse({
        "events": events,
        "total": total,
        "limit": limit,
        "offset": offset,
    })


# ────────────────────────────────────────────────────────────────────────────
# GET /api/v1/events/<name>  (internal)
# ────────────────────────────────────────────────────────────────────────────

def _event_detail(_request, name: str):
    try:
        entry = EventCatalog.objects.get(name=name)
    except EventCatalog.DoesNotExist:
        return JsonResponse({"error": f"event not found: {name}"}, status=404)
    return JsonResponse(_serialize_event(entry, include_schema=True))


# ────────────────────────────────────────────────────────────────────────────
# POST /api/v1/events  (internal)
# ────────────────────────────────────────────────────────────────────────────

def _create_event(request):
    """Create a new event with raw JSON Schema.

    Request body:
    {
        "name": "billing.invoice_generated",
        "description": "Invoice generated for a customer",
        "source": "server" | "client",
        "owner_team": "Billing",
        "tags": ["finance", "invoice"],
        "json_schema": { ... },     // raw JSON Schema document
        "sample_payload": { ... }   // optional, must be a dict
    }
    """
    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "invalid json body"}, status=400)
    if not isinstance(body, dict):
        return JsonResponse({"error": "body must be an object"}, status=400)

    # ── Required fields ──
    name = (body.get("name") or "").strip()
    description = (body.get("description") or "").strip()
    source = (body.get("source") or "").strip()
    owner_team = (body.get("owner_team") or "").strip()
    status = (body.get("status") or "active").strip()

    errors = []
    if not name:
        errors.append("name is required")
    elif not EVENT_NAME_REGEX.match(name):
        errors.append(
            "name must match ^[a-z][a-z0-9_]*\\.[a-z][a-z0-9_]*$ "
            "(e.g. 'billing.invoice_generated')"
        )
    if not description:
        errors.append("description is required")
    if source not in ALLOWED_SOURCES:
        errors.append(f"source must be one of {sorted(ALLOWED_SOURCES)}")
    if not owner_team:
        errors.append("owner_team is required")
    # New events can only be created as 'active' or 'planned'. Deprecating
    # is a separate action (DELETE /api/v1/events/<name>) and only applies
    # to existing events.
    creatable_statuses = {"active", "planned"}
    if status not in creatable_statuses:
        errors.append(
            f"status must be one of {sorted(creatable_statuses)} at creation time"
            " (deprecate an existing event via DELETE instead)"
        )

    json_schema = body.get("json_schema")
    if not isinstance(json_schema, dict):
        errors.append("json_schema must be an object")

    if errors:
        return JsonResponse({"errors": errors}, status=400)

    # ── Validate JSON Schema syntax ──
    try:
        from jsonschema import Draft202012Validator
        Draft202012Validator.check_schema(json_schema)
    except Exception as exc:  # noqa: BLE001
        return JsonResponse(
            {"errors": [f"invalid JSON Schema: {exc}"]}, status=400
        )

    # ── Uniqueness check ──
    if EventCatalog.objects.filter(name=name).exists():
        return JsonResponse(
            {"errors": [f"event with name '{name}' already exists"]},
            status=409,
        )

    # ── Optional sample_payload ──
    sample_payload = body.get("sample_payload")
    if sample_payload is not None and not isinstance(sample_payload, dict):
        return JsonResponse(
            {"errors": ["sample_payload must be an object if provided"]},
            status=400,
        )

    # ── Tags can be list or string ──
    tags = body.get("tags", "")
    if isinstance(tags, list):
        tags = ",".join(str(t).strip() for t in tags if str(t).strip())

    # ── Create the catalog row + initial schema row ──
    entry = EventCatalog.objects.create(
        name=name,
        description=description,
        source=source,
        owner_team=owner_team,
        tags=tags,
        status=status,
        sample_payload=sample_payload,
    )
    EventSchema.objects.create(
        event=entry,
        version=1,
        json_schema=json_schema,
        is_active=True,
    )

    log.info("created event: %s", name)
    return JsonResponse(_serialize_event(entry, include_schema=True), status=201)


# ────────────────────────────────────────────────────────────────────────────
# DELETE /api/v1/events/<name>  (internal)
# ────────────────────────────────────────────────────────────────────────────

def _deprecate_event(_request, name: str):
    """Soft delete: set status to 'deprecated'."""
    try:
        entry = EventCatalog.objects.get(name=name)
    except EventCatalog.DoesNotExist:
        return JsonResponse({"error": f"event not found: {name}"}, status=404)

    if entry.status == "deprecated":
        return JsonResponse(_serialize_event(entry), status=200)

    entry.status = "deprecated"
    entry.save(update_fields=["status", "updated_at"])
    log.info("deprecated event: %s", name)
    return JsonResponse(_serialize_event(entry), status=200)


# ────────────────────────────────────────────────────────────────────────────
# GET /api/v1/teams
# ────────────────────────────────────────────────────────────────────────────

@require_GET
@require_token
def list_teams(_request):
    """Return distinct owner_team values from the catalog (sorted)."""
    teams = list(
        EventCatalog.objects.values_list("owner_team", flat=True)
        .distinct()
        .order_by("owner_team")
    )
    return JsonResponse({"teams": teams})
