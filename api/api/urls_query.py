"""URL routes for the django-query service. Query + admin + auth."""
from django.urls import path

from analytics.views import healthz_query
from analytics.catalog_views import events_collection, event_resource, list_teams
from analytics.panel_views import overview, trend
from analytics.funnel_views import (
    funnels_collection,
    funnel_resource,
    compute_funnel,
)

urlpatterns = [
    path("healthz", healthz_query, name="healthz"),

    # Catalog
    path("api/v1/events", events_collection, name="events_collection"),
    path("api/v1/events/<str:name>", event_resource, name="event_resource"),
    path("api/v1/teams", list_teams, name="list_teams"),

    # Saved funnels (CRUD)
    path("api/v1/funnels", funnels_collection, name="funnels_collection"),
    path("api/v1/funnels/<int:pk>", funnel_resource, name="funnel_resource"),

    # Panels
    path("api/v1/panels/overview", overview, name="panels_overview"),
    path("api/v1/panels/trend", trend, name="panels_trend"),
    path("api/v1/panels/funnel", compute_funnel, name="panels_funnel"),
]
